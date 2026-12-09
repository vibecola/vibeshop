package main

import (
	"context"
	"embed"
	"errors"
	"fmt"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

//go:embed migrations/*.sql
var migrations embed.FS

var (
	errNotFound        = errors.New("выпуск не найден")
	errCampaignEnded   = errors.New("срок действия выпуска истёк")
	errAlreadyStarted  = errors.New("рассылка уже запущена")
	errNoRecipients    = errors.New("нет доступных получателей")
	errRequestConflict = errors.New("ключ отправки уже использован для другого уведомления")
)

type store struct{ pool *pgxpool.Pool }

// Legacy registrations use the explicit account preference. New installations
// must consent on the device and also respect an explicit account opt-out.
const permitsPush = `COALESCE(d.consent AND COALESCE(p.enabled, true), p.enabled, false)`

func (db store) migrate(ctx context.Context) error {
	tx, err := db.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(724901089)"); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `CREATE TABLE IF NOT EXISTS notifications_migrations (name text PRIMARY KEY)`); err != nil {
		return err
	}
	entries, err := migrations.ReadDir("migrations")
	if err != nil {
		return err
	}
	for _, entry := range entries {
		var applied bool
		if err := tx.QueryRow(ctx, "SELECT EXISTS (SELECT 1 FROM notifications_migrations WHERE name = $1)", entry.Name()).Scan(&applied); err != nil {
			return err
		}
		if applied {
			continue
		}
		sql, err := migrations.ReadFile("migrations/" + entry.Name())
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, string(sql), pgx.QueryExecModeSimpleProtocol); err != nil {
			return fmt.Errorf("migration %s: %w", entry.Name(), err)
		}
		if _, err := tx.Exec(ctx, "INSERT INTO notifications_migrations (name) VALUES ($1)", entry.Name()); err != nil {
			return err
		}
	}
	return tx.Commit(ctx)
}

func (db store) preference(ctx context.Context, account int64) (*pb.Preference, error) {
	return readPreference(ctx, db.pool, account)
}

func (db store) setPreference(ctx context.Context, account int64, enabled bool, updatedAt time.Time) (*pb.Preference, error) {
	return db.updatePreferences(ctx, account, &enabled, nil, updatedAt)
}

// Lifecycle writes run briefly in a single transaction. A second registration
// may move a provider token, and a delayed revocation may race that registration.
func (db store) withLifecycle(ctx context.Context, run func(pgx.Tx) error) error {
	tx, err := db.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(724901090)"); err != nil {
		return err
	}
	if err := run(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (db store) upsertDevice(ctx context.Context, req *pb.UpsertDeviceRequest, registeredAt time.Time) error {
	return db.withLifecycle(ctx, func(tx pgx.Tx) error {
		var protected bool
		err := tx.QueryRow(ctx, `
			SELECT EXISTS (SELECT 1 FROM devices WHERE installation_secret_hash IS NOT NULL
			    AND (installation_id=$1 OR (platform=$2 AND environment=$3 AND token=NULLIF($4, ''))
			         OR (account_id=$5 AND session_device_id=$1)))`,
			req.InstallationId, req.Platform, req.Environment, req.Token, req.AccountId,
		).Scan(&protected)
		if err != nil {
			return err
		}
		if protected {
			return errInstallationCredential
		}
		// Order ownership by the original login, then registration time within that login.
		var stale bool
		err = tx.QueryRow(ctx, `
			SELECT EXISTS (SELECT 1 FROM account_revocations WHERE account_id=$1 AND revoked_at >= $6)
			    OR EXISTS (SELECT 1 FROM device_revocations WHERE account_id=$1 AND installation_id=$2 AND revoked_at >= $6)
			    OR EXISTS (
			        SELECT 1 FROM devices
			        WHERE (login_generation, registered_at) >= ($7, $6)
			          AND (installation_id=$2 OR (platform=$3 AND environment=$4 AND token=NULLIF($5, '')))
			    )`,
			req.AccountId, req.InstallationId, req.Platform, req.Environment, req.Token, registeredAt, req.LoginGeneration,
		).Scan(&stale)
		if err != nil || stale {
			return err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE devices SET token=NULL, active=false, registered_at=$5, login_generation=$6
			WHERE platform=$1 AND environment=$2 AND token=NULLIF($3, '') AND installation_id<>$4`,
			req.Platform, req.Environment, req.Token, req.InstallationId, registeredAt, req.LoginGeneration); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, `
			INSERT INTO devices (account_id, installation_id, platform, environment, token, os_allowed, registered_at, login_generation)
			VALUES ($1, $2, $3, $4, NULLIF($5, ''), $6, $7, $8)
			ON CONFLICT (installation_id) DO UPDATE SET
				binding_id = CASE WHEN devices.account_id = EXCLUDED.account_id AND
				                        devices.platform = EXCLUDED.platform AND devices.environment = EXCLUDED.environment
				                   THEN devices.binding_id ELSE gen_random_uuid() END,
				account_id = EXCLUDED.account_id, platform = EXCLUDED.platform, environment = EXCLUDED.environment,
				token = EXCLUDED.token, active=true, os_allowed = EXCLUDED.os_allowed,
				registered_at = EXCLUDED.registered_at, login_generation = EXCLUDED.login_generation`,
			req.AccountId, req.InstallationId, req.Platform, req.Environment, req.Token, req.OsAllowed, registeredAt, req.LoginGeneration)
		return err
	})
}

func (db store) removeDevice(ctx context.Context, account int64, installation string, revokedAt time.Time) error {
	return db.withLifecycle(ctx, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `
			INSERT INTO device_revocations (account_id, installation_id, revoked_at) VALUES ($1, $2, $3)
			ON CONFLICT (account_id, installation_id) DO UPDATE
			SET revoked_at = GREATEST(device_revocations.revoked_at, EXCLUDED.revoked_at)`, account, installation, revokedAt); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE devices SET account_id=0, binding_id=gen_random_uuid(), session_device_id=NULL, registration_recovery=NULL
			WHERE account_id=$1 AND COALESCE(session_device_id, installation_id)=$2 AND registered_at <= $3
			    AND installation_secret_hash IS NOT NULL`, account, installation, revokedAt); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, "DELETE FROM devices WHERE account_id=$1 AND installation_id=$2 AND registered_at <= $3",
			account, installation, revokedAt)
		return err
	})
}

func (db store) removeAccount(ctx context.Context, account int64, revokedAt time.Time) error {
	return db.withLifecycle(ctx, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `
			INSERT INTO account_revocations (account_id, revoked_at) VALUES ($1, $2)
			ON CONFLICT (account_id) DO UPDATE
			SET revoked_at = GREATEST(account_revocations.revoked_at, EXCLUDED.revoked_at)`, account, revokedAt); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, "DELETE FROM devices WHERE account_id=$1 AND registered_at <= $2", account, revokedAt); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, "DELETE FROM preferences WHERE account_id=$1 AND updated_at <= $2", account, revokedAt); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, "DELETE FROM notification_category_preferences WHERE account_id=$1 AND updated_at <= $2", account, revokedAt)
		return err
	})
}

func (db store) audience(ctx context.Context, platforms []string) (*pb.Audience, error) {
	var audience pb.Audience
	err := db.pool.QueryRow(ctx, `
		WITH audience_devices AS (
		    SELECT d.account_id, d.os_allowed, d.os_allowed AND d.token IS NOT NULL AND
		           `+permitsPush+` AND d.platform = ANY($1::text[]) AND d.environment = 'production'
		           AND COALESCE(cp.enabled, true) AS reachable
		    FROM devices d LEFT JOIN preferences p USING (account_id)
		    LEFT JOIN notification_category_preferences cp ON cp.account_id=d.account_id AND cp.category_id=$2
		    WHERE d.active
		)
		SELECT (SELECT count(*) FROM preferences WHERE enabled),
		       count(DISTINCT account_id) FILTER (WHERE account_id>0 AND os_allowed),
		       count(DISTINCT account_id) FILTER (WHERE account_id>0 AND reachable),
		       count(*) FILTER (WHERE account_id=0 AND os_allowed),
		       count(*) FILTER (WHERE account_id=0 AND reachable),
		       count(*) FILTER (WHERE reachable)
		FROM audience_devices`, platforms, campaignCategory,
	).Scan(&audience.EnabledAccounts, &audience.OsAllowedAccounts, &audience.ReachableAccounts,
		&audience.GuestAllowedInstallations, &audience.GuestReachableInstallations, &audience.ReachableDevices)
	return &audience, err
}

func dateString(value time.Time) string {
	if value.IsZero() {
		return ""
	}
	return value.UTC().Format(time.RFC3339Nano)
}
