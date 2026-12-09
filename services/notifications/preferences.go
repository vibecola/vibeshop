package main

import (
	"context"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
)

const (
	campaignCategory = "campaign"
	orderCategory    = "order_status"
	photoCategory    = "photo_status"
)

func validCategory(category string) bool {
	return category == campaignCategory || category == orderCategory || category == photoCategory
}

func readPreference(ctx context.Context, source interface {
	QueryRow(context.Context, string, ...any) pgx.Row
}, account int64) (*pb.Preference, error) {
	result := &pb.Preference{}
	var changed *time.Time
	err := source.QueryRow(ctx, `
		SELECT COALESCE(p.enabled, EXISTS (SELECT 1 FROM devices WHERE account_id=$1 AND consent)),
		       GREATEST(p.updated_at, categories.updated_at), categories.choices
		FROM (
		    SELECT max(updated_at) AS updated_at,
		           COALESCE(jsonb_object_agg(category_id, enabled), '{}'::jsonb) AS choices
		    FROM notification_category_preferences WHERE account_id=$1
		) categories
		LEFT JOIN preferences p ON p.account_id=$1`, account,
	).Scan(&result.Enabled, &changed, &result.Categories)
	if err != nil {
		return nil, err
	}
	for _, category := range []string{campaignCategory, orderCategory, photoCategory} {
		if _, exists := result.Categories[category]; !exists {
			result.Categories[category] = true
		}
	}
	if changed != nil {
		result.UpdatedAt = dateString(*changed)
	}
	return result, nil
}

func (db store) updatePreferences(ctx context.Context, account int64, enabled *bool, categories map[string]bool, updatedAt time.Time) (*pb.Preference, error) {
	var preference *pb.Preference
	err := db.withLifecycle(ctx, func(tx pgx.Tx) error {
		var revoked bool
		err := tx.QueryRow(ctx, `
			SELECT EXISTS (SELECT 1 FROM account_revocations WHERE account_id=$1 AND revoked_at >= $2)`,
			account, updatedAt,
		).Scan(&revoked)
		if err != nil {
			return err
		}
		if !revoked && enabled != nil {
			if _, err := tx.Exec(ctx, `
				INSERT INTO preferences (account_id, enabled, updated_at) VALUES ($1, $2, $3)
				ON CONFLICT (account_id) DO UPDATE SET enabled=EXCLUDED.enabled, updated_at=EXCLUDED.updated_at
				WHERE preferences.updated_at < EXCLUDED.updated_at`, account, *enabled, updatedAt); err != nil {
				return err
			}
		}
		if !revoked && len(categories) > 0 {
			keys := make([]string, 0, len(categories))
			values := make([]bool, 0, len(categories))
			for key, value := range categories {
				keys = append(keys, key)
				values = append(values, value)
			}
			if _, err := tx.Exec(ctx, `
				INSERT INTO notification_category_preferences (account_id, category_id, enabled, updated_at)
				SELECT $1, category_id, enabled, $4
				FROM unnest($2::text[], $3::bool[]) AS updates(category_id, enabled)
				ON CONFLICT (account_id, category_id) DO UPDATE SET
				    enabled=EXCLUDED.enabled, updated_at=EXCLUDED.updated_at
				WHERE notification_category_preferences.updated_at < EXCLUDED.updated_at`,
				account, keys, values, updatedAt); err != nil {
				return err
			}
		}
		preference, err = readPreference(ctx, tx, account)
		return err
	})
	return preference, err
}
