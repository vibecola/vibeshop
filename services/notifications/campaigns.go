package main

import (
	"context"
	"errors"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
)

const campaignSelect = `
	SELECT c.id, c.title, c.body, c.deep_link, c.expires_at, c.created_at, c.started_at,
	       CASE WHEN c.started_at IS NULL THEN 'draft'
	            WHEN counts.pending > 0 THEN 'running' ELSE 'completed' END,
	       counts.accepted, counts.pending, counts.skipped, counts.failed, COALESCE(c.target_account_id, 0)
	FROM campaigns c
	CROSS JOIN LATERAL (
	    SELECT count(*) FILTER (WHERE status='accepted') AS accepted,
	           count(*) FILTER (WHERE status='pending') AS pending,
	           count(*) FILTER (WHERE status='skipped') AS skipped,
	           count(*) FILTER (WHERE status='failed') AS failed
	    FROM deliveries WHERE campaign_id=c.id AND NOT test
	) counts`

func scanCampaign(row pgx.Row) (*pb.Campaign, error) {
	var campaign pb.Campaign
	var expiresAt, createdAt time.Time
	var startedAt *time.Time
	err := row.Scan(&campaign.Id, &campaign.Title, &campaign.Body, &campaign.DeepLink, &expiresAt,
		&createdAt, &startedAt, &campaign.Status, &campaign.Accepted, &campaign.Pending,
		&campaign.Skipped, &campaign.Failed, &campaign.TargetAccountId)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, errNotFound
	}
	if err != nil {
		return nil, err
	}
	campaign.ExpiresAt, campaign.CreatedAt = dateString(expiresAt), dateString(createdAt)
	if startedAt != nil {
		campaign.StartedAt = dateString(*startedAt)
	}
	return &campaign, nil
}

func (db store) getCampaign(ctx context.Context, id int64) (*pb.Campaign, error) {
	return scanCampaign(db.pool.QueryRow(ctx, campaignSelect+" WHERE c.id=$1", id))
}

func (db store) listCampaigns(ctx context.Context) ([]*pb.Campaign, error) {
	rows, err := db.pool.Query(ctx, campaignSelect+" ORDER BY c.id DESC")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var campaigns []*pb.Campaign
	for rows.Next() {
		campaign, err := scanCampaign(rows)
		if err != nil {
			return nil, err
		}
		campaigns = append(campaigns, campaign)
	}
	return campaigns, rows.Err()
}

func (db store) saveCampaign(ctx context.Context, req *pb.SaveCampaignRequest, expiresAt time.Time) (*pb.Campaign, error) {
	id := req.Id
	if id == 0 {
		err := db.pool.QueryRow(ctx, `
			INSERT INTO campaigns (title, body, deep_link, expires_at, created_by)
			VALUES ($1, $2, $3, $4, $5) RETURNING id`,
			req.Title, req.Body, req.DeepLink, expiresAt, req.AdminId,
		).Scan(&id)
		if err != nil {
			return nil, err
		}
	} else {
		tag, err := db.pool.Exec(ctx, `
			UPDATE campaigns SET title=$2, body=$3, deep_link=$4, expires_at=$5
			WHERE id=$1 AND started_at IS NULL`,
			id, req.Title, req.Body, req.DeepLink, expiresAt)
		if err != nil {
			return nil, err
		}
		if tag.RowsAffected() == 0 {
			if _, err := db.getCampaign(ctx, id); err != nil {
				return nil, err
			}
			return nil, errAlreadyStarted
		}
	}
	return db.getCampaign(ctx, id)
}

func (db store) startCampaign(ctx context.Context, req *pb.CampaignAction, platforms []string) (*pb.Campaign, error) {
	tx, err := db.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)

	var expiresAt, now time.Time
	var startedAt *time.Time
	err = tx.QueryRow(ctx, `
		SELECT expires_at, started_at, clock_timestamp()
		FROM campaigns WHERE id=$1 AND target_account_id IS NULL FOR UPDATE`, req.Id,
	).Scan(&expiresAt, &startedAt, &now)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, errNotFound
	}
	if err != nil {
		return nil, err
	}
	if startedAt == nil {
		if !expiresAt.After(now) {
			return nil, errCampaignEnded
		}
		if err := enqueueProduction(ctx, tx, req.Id, expiresAt, platforms, nil, campaignCategory); err != nil {
			return nil, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE campaigns SET started_at=clock_timestamp(), started_by=$2 WHERE id=$1`,
			req.Id, req.AdminId); err != nil {
			return nil, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return db.getCampaign(ctx, req.Id)
}

func enqueueProduction(ctx context.Context, tx pgx.Tx, id int64, expiresAt time.Time, platforms []string, accountID *int64, category string) error {
	tag, err := tx.Exec(ctx, `
		INSERT INTO deliveries (campaign_id, installation_id, binding_id, account_id, expires_at)
		SELECT $1, d.installation_id, d.binding_id, d.account_id, $2
		FROM devices d LEFT JOIN preferences p USING (account_id)
		LEFT JOIN notification_category_preferences cp ON cp.account_id=d.account_id AND cp.category_id=$5
		WHERE `+permitsPush+` AND d.active AND d.os_allowed AND d.token IS NOT NULL AND d.platform = ANY($3::text[])
		      AND d.environment = 'production' AND ($4::bigint IS NULL OR d.account_id=$4)
		      AND COALESCE(cp.enabled, true)`,
		id, expiresAt, platforms, accountID, category)
	if err == nil && tag.RowsAffected() == 0 {
		return errNoRecipients
	}
	return err
}

func (db store) sendAccountPush(ctx context.Context, req *pb.SendAccountPushRequest, requestID pgtype.UUID, platforms []string) (*pb.Campaign, error) {
	tx, err := db.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)

	var id int64
	var expiresAt time.Time
	err = tx.QueryRow(ctx, `
		INSERT INTO campaigns (title, body, deep_link, expires_at, created_by, started_at, started_by,
		                       target_account_id, request_id, category_id)
		VALUES ($1, $2, $3, now() + interval '1 day', $4, now(), $4, $5, $6, $7)
		ON CONFLICT (created_by, request_id) DO NOTHING
		RETURNING id, expires_at`,
		req.Title, req.Body, req.DeepLink, req.AdminId, req.AccountId, requestID, req.CategoryId,
	).Scan(&id, &expiresAt)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		var matches bool
		err = tx.QueryRow(ctx, `
			SELECT id, ROW(title, body, deep_link, target_account_id, category_id) = ROW($3::text, $4::text, $5::text, $6::bigint, $7::text)
			FROM campaigns WHERE created_by=$1 AND request_id=$2`,
			req.AdminId, requestID, req.Title, req.Body, req.DeepLink, req.AccountId, req.CategoryId,
		).Scan(&id, &matches)
		if err == nil && !matches {
			return nil, errRequestConflict
		}
	case err == nil:
		err = enqueueProduction(ctx, tx, id, expiresAt, platforms, &req.AccountId, req.CategoryId)
	}
	if err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return db.getCampaign(ctx, id)
}

func (db store) enqueueTest(ctx context.Context, req *pb.SendTestRequest, platforms []string) error {
	tag, err := db.pool.Exec(ctx, `
		INSERT INTO deliveries (campaign_id, installation_id, binding_id, account_id, test, test_payload, expires_at)
		SELECT c.id, d.installation_id, d.binding_id, d.account_id, true,
		       jsonb_build_object('title', c.title, 'body', c.body, 'deep_link', c.deep_link),
		       LEAST(c.expires_at, now() + interval '15 minutes')
		FROM campaigns c CROSS JOIN devices d
		LEFT JOIN preferences p USING (account_id)
		LEFT JOIN notification_category_preferences cp ON cp.account_id=d.account_id AND cp.category_id=c.category_id
		WHERE c.id=$1 AND c.target_account_id IS NULL AND c.expires_at > now() AND d.account_id=$2 AND `+permitsPush+`
		      AND d.active AND d.os_allowed AND d.token IS NOT NULL AND d.platform = ANY($3::text[])
		      AND COALESCE(cp.enabled, true)`,
		req.Id, req.AccountId, platforms)
	if err != nil {
		return err
	}
	if tag.RowsAffected() > 0 {
		return nil
	}
	campaign, err := db.getCampaign(ctx, req.Id)
	if err != nil {
		return err
	}
	expires, _ := time.Parse(time.RFC3339Nano, campaign.ExpiresAt)
	if !expires.After(time.Now()) {
		return errCampaignEnded
	}
	return errNoRecipients
}
