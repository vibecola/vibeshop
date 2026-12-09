package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
)

var (
	errInstallationCredential  = errors.New("требуется ключ установки")
	errInstallationConflict    = errors.New("пуш-токен уже принадлежит другой установке")
	errInstallationEnvironment = errors.New("sandbox доступен только на iOS")
	errStaleRegistration       = errors.New("регистрация устарела")
)

func (db store) registerInstallation(ctx context.Context, req *pb.RegisterInstallationRequest, observedAt time.Time, recovery *installationRecovery) (string, error) {
	var issuedToken string
	err := db.withLifecycle(ctx, func(tx pgx.Tx) error {
		var registrationHash, recoveryPayload []byte
		if recovery != nil {
			registrationHash = recovery.hash[:]
			err := tx.QueryRow(ctx, "SELECT registration_recovery FROM devices WHERE registration_key_hash=$1",
				registrationHash).Scan(&recoveryPayload)
			if err == nil {
				if len(recoveryPayload) == 0 {
					return errRegistrationKeyConfirmed
				}
				token, err := recovery.aead.Open(nil, nil, recoveryPayload, recovery.request)
				if err != nil {
					return errRegistrationKeyReused
				}
				issuedToken = string(token)
				return nil
			}
			if !errors.Is(err, pgx.ErrNoRows) {
				return err
			}
		}
		var hash []byte
		if req.InstallationToken != "" {
			digest := sha256.Sum256([]byte(req.InstallationToken))
			hash = digest[:]
		}
		var id, platform, environment string
		var token *string
		var osAllowed bool
		var currentGeneration int64
		var metadataTime time.Time
		err := tx.QueryRow(ctx, `
			SELECT installation_id, login_generation, platform, environment, token, os_allowed,
			       COALESCE(metadata_updated_at, registered_at)
			FROM devices
			WHERE installation_secret_hash=$1
			    OR ($1::bytea IS NULL AND installation_secret_hash IS NULL
			        AND account_id=$2 AND $2 > 0 AND installation_id=$3)`,
			hash, req.AccountId, req.SessionDeviceId,
		).Scan(&id, &currentGeneration, &platform, &environment, &token, &osAllowed, &metadataTime)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			if hash != nil {
				return errInstallationCredential
			}
			platform, environment = req.Platform, "production"
		case err != nil:
			return err
		case req.Platform != "" && platform != req.Platform:
			return errInstallationCredential
		}
		if !observedAt.After(metadataTime) || req.AccountId > 0 && req.LoginGeneration < currentGeneration {
			return errStaleRegistration
		}
		if req.Environment != nil {
			environment = *req.Environment
		}
		if environment == "sandbox" && platform != "ios" {
			return errInstallationEnvironment
		}
		if req.Token != nil {
			token = req.Token
		}
		if req.OsAllowed != nil {
			osAllowed = *req.OsAllowed
		}
		var revoked, tokenInUse bool
		err = tx.QueryRow(ctx, `
			SELECT EXISTS (SELECT 1 FROM account_revocations WHERE account_id=$1 AND revoked_at >= $5)
			    OR EXISTS (SELECT 1 FROM device_revocations WHERE account_id=$1 AND installation_id=$7 AND revoked_at >= $5),
			       EXISTS (SELECT 1 FROM devices WHERE installation_id<>$2 AND platform=$3
			           AND environment=$4 AND token=NULLIF($6, ''))`,
			req.AccountId, id, platform, environment, observedAt, token, req.SessionDeviceId,
		).Scan(&revoked, &tokenInUse)
		if err != nil {
			return err
		}
		if revoked {
			return errStaleRegistration
		}
		if tokenInUse {
			return errInstallationConflict
		}
		if len(hash) == 0 {
			var random [32]byte
			if _, err := rand.Read(random[:]); err != nil {
				return err
			}
			issuedToken = base64.RawURLEncoding.EncodeToString(random[:])
			digest := sha256.Sum256([]byte(issuedToken))
			hash = digest[:]
			if recovery != nil {
				recoveryPayload = recovery.aead.Seal(nil, nil, []byte(issuedToken), recovery.request)
			}
		}
		_, err = tx.Exec(ctx, `
			INSERT INTO devices (installation_id, account_id, platform, environment, token, os_allowed,
			                     registered_at, login_generation, installation_secret_hash, consent,
			                     metadata_updated_at, session_device_id, registration_key_hash, registration_recovery)
			VALUES (COALESCE(NULLIF($1, ''), gen_random_uuid()::text), $2, $3, $4, NULLIF($5, ''), $6, $7, $8, $9,
			        COALESCE($10, false), $7, NULLIF($11, ''), $12, $13)
			ON CONFLICT (installation_id) DO UPDATE SET
			    binding_id = CASE WHEN ($2 > 0 AND (devices.account_id <> $2 OR
			                              COALESCE(devices.session_device_id, devices.installation_id) <> $11))
			                          OR devices.environment <> $4 THEN gen_random_uuid() ELSE devices.binding_id END,
			    account_id = CASE WHEN $2 > 0 THEN $2 ELSE devices.account_id END,
			    session_device_id = CASE WHEN $2 > 0 THEN $11 ELSE devices.session_device_id END,
			    login_generation = GREATEST(devices.login_generation, $8),
			    registered_at = CASE WHEN $2 > 0 THEN $7 ELSE devices.registered_at END,
			    environment = $4, token = NULLIF($5, ''), os_allowed = $6, active = true,
			    installation_secret_hash = $9, metadata_updated_at = $7,
			    registration_key_hash = COALESCE($12, devices.registration_key_hash),
			    registration_recovery = $13,
			    consent = COALESCE($10, devices.consent,
			                       (SELECT enabled FROM preferences WHERE account_id = devices.account_id), false)`,
			id, req.AccountId, platform, environment, token, osAllowed,
			observedAt, req.LoginGeneration, hash, req.Consent, req.SessionDeviceId, registrationHash, recoveryPayload)
		return err
	})
	return issuedToken, err
}
