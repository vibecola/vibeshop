package main

import (
	"context"
	"errors"
	"math/rand/v2"
	"time"

	"github.com/jackc/pgx/v5"
)

type delivery struct {
	id           int64
	lease        string
	attempts     int
	installation string
	platform     string
	registeredAt *time.Time
	push         pushMessage
}

func (db store) claim(ctx context.Context) (delivery, error) {
	var job delivery
	err := db.pool.QueryRow(ctx, `
		WITH picked AS (
		    SELECT id FROM deliveries
		    WHERE status='pending' AND available_at <= clock_timestamp()
		      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
		    ORDER BY available_at, id
		    LIMIT 1 FOR UPDATE SKIP LOCKED
		), claimed AS (
		    UPDATE deliveries j SET lease_id=gen_random_uuid(),
		        lease_until=clock_timestamp() + interval '45 seconds', attempts=j.attempts+1
		    FROM picked WHERE j.id=picked.id
		    RETURNING j.*
		)
		SELECT j.id, j.lease_id::text, j.attempts, j.installation_id,
		       j.campaign_id, j.test, j.expires_at,
		       COALESCE(j.test_payload->>'title', c.title), COALESCE(j.test_payload->>'body', c.body),
		       COALESCE(j.test_payload->>'deep_link', c.deep_link), c.target_account_id IS NOT NULL, c.category_id,
		       COALESCE(d.platform, ''), COALESCE(d.environment, ''), COALESCE(d.token, ''),
		       COALESCE(d.metadata_updated_at, d.registered_at)
		FROM claimed j JOIN campaigns c ON c.id=j.campaign_id
		LEFT JOIN preferences p ON p.account_id=j.account_id
		LEFT JOIN notification_category_preferences cp ON cp.account_id=j.account_id AND cp.category_id=c.category_id
		LEFT JOIN devices d ON d.installation_id=j.installation_id AND d.binding_id=j.binding_id
		   AND d.account_id=j.account_id AND `+permitsPush+` AND d.active AND d.os_allowed AND COALESCE(cp.enabled, true)`,
	).Scan(&job.id, &job.lease, &job.attempts, &job.installation, &job.push.campaignID,
		&job.push.test, &job.push.expiresAt, &job.push.title, &job.push.body, &job.push.deepLink, &job.push.accountPush, &job.push.categoryID,
		&job.platform, &job.push.environment, &job.push.token, &job.registeredAt)
	return job, err
}

// settle fences stale workers by lease ID. An invalid-token response must not
// revoke a token that was re-registered or moved during a provider request.
func (db store) settle(ctx context.Context, job delivery, state, code string, next time.Time, invalid bool) error {
	_, err := db.pool.Exec(ctx, `
		WITH settled AS (
		    UPDATE deliveries SET status=$3, last_error=NULLIF($4, ''), available_at=$5,
		                          lease_id=NULL, lease_until=NULL
		    WHERE id=$1 AND lease_id::text=$2 AND status='pending'
		    RETURNING installation_id, binding_id
		)
		UPDATE devices d SET token=NULL, active=false
		FROM settled s
		WHERE $6 AND d.installation_id=s.installation_id AND d.binding_id=s.binding_id
		      AND d.token=$7 AND COALESCE(d.metadata_updated_at, d.registered_at)=$8`,
		job.id, job.lease, state, code, next, invalid, job.push.token, job.registeredAt)
	return err
}

type worker struct {
	db        store
	providers map[string]pushProvider
	wake      <-chan struct{}
}

func (worker worker) run(ctx context.Context) {
	for ctx.Err() == nil {
		job, err := worker.db.claim(ctx)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			worker.wait(ctx)
		case err != nil:
			if ctx.Err() == nil {
				logStorageError("claim push delivery", err)
			}
			worker.wait(ctx)
		default:
			if err := worker.deliver(ctx, job); err != nil && ctx.Err() == nil {
				logStorageError("settle push delivery", err, "delivery_id", job.id)
			}
		}
	}
}

func (worker worker) wait(ctx context.Context) {
	timer := time.NewTimer(time.Second)
	defer timer.Stop()
	select {
	case <-ctx.Done():
	case <-worker.wake:
	case <-timer.C:
	}
}

func (worker worker) deliver(ctx context.Context, job delivery) error {
	now := time.Now()
	if !job.push.expiresAt.After(now) || job.push.token == "" {
		return worker.db.settle(ctx, job, "skipped", "expired_or_ineligible", now, false)
	}
	provider := worker.providers[job.platform]
	if provider == nil {
		return worker.db.settle(ctx, job, "failed", "provider_not_configured", now, false)
	}
	callCtx, cancel := context.WithDeadline(ctx, minTime(now.Add(8*time.Second), job.push.expiresAt))
	result := provider.send(callCtx, job.push)
	cancel()
	if result.accepted {
		// Record a known acceptance even when graceful shutdown canceled the
		// worker context while the provider response was in flight.
		settleCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Second)
		defer cancel()
		return worker.db.settle(settleCtx, job, "accepted", "", now, false)
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if result.retry && job.attempts < 8 {
		backoff := time.Second << min(job.attempts+1, 9)
		backoff += time.Duration(rand.Int64N(int64(backoff / 4)))
		next := time.Now().Add(max(backoff, result.retryAfter))
		if job.push.expiresAt.After(next) {
			return worker.db.settle(ctx, job, "pending", result.code, next, false)
		}
	}
	return worker.db.settle(ctx, job, "failed", result.code, now, result.invalidToken)
}

func minTime(a, b time.Time) time.Time {
	if a.Before(b) {
		return a
	}
	return b
}
