package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"sync"
	"testing"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

func testDatabase(t *testing.T) (context.Context, store) {
	t.Helper()
	dsn := os.Getenv("NOTIFICATIONS_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("set NOTIFICATIONS_TEST_DATABASE_URL to run PostgreSQL integration tests")
	}
	ctx := t.Context()
	admin, err := pgxpool.New(ctx, dsn)
	requireNoError(t, err)
	schema := pgx.Identifier{fmt.Sprintf("notifications_test_%d", time.Now().UnixNano())}.Sanitize()
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		defer admin.Close()
		cleanup, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if _, err := admin.Exec(cleanup, "DROP SCHEMA "+schema+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	cfg, err := pgxpool.ParseConfig(dsn)
	requireNoError(t, err)
	cfg.ConnConfig.RuntimeParams["search_path"] = schema + ", public"
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	requireNoError(t, err)
	t.Cleanup(pool.Close)
	db := store{pool: pool}
	requireNoError(t, db.migrate(ctx))
	requireNoError(t, db.migrate(ctx))
	return ctx, db
}

func requireNoError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func register(t *testing.T, ctx context.Context, db store, account int64, installation, token string, when time.Time) {
	t.Helper()
	requireNoError(t, db.upsertDevice(ctx, &pb.UpsertDeviceRequest{
		AccountId: account, InstallationId: installation, Platform: "ios", Environment: "production",
		Token: token, OsAllowed: true, LoginGeneration: 1,
	}, when))
}

func TestStoreCampaignStartsOnceAndRecoversLease(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	_, err := db.setPreference(ctx, 10, true, now)
	requireNoError(t, err)
	register(t, ctx, db, 10, "first", "token-one", now)
	register(t, ctx, db, 10, "second", "token-two", now)
	register(t, ctx, db, 20, "third", "", now)

	platforms := []string{"ios"}
	audience, err := db.audience(ctx, platforms)
	requireNoError(t, err)
	if audience.EnabledAccounts != 1 || audience.OsAllowedAccounts != 2 || audience.ReachableAccounts != 1 {
		t.Fatalf("unexpected audience %+v", audience)
	}
	campaign, err := db.saveCampaign(ctx, &pb.SaveCampaignRequest{
		AdminId: 99, Title: "Скидка недели", Body: "Каталог", DeepLink: "/catalog",
	}, now.Add(time.Hour))
	requireNoError(t, err)
	req := &pb.CampaignAction{Id: campaign.Id, AdminId: 99}
	if _, err := db.startCampaign(ctx, req, nil); !errors.Is(err, errNoRecipients) {
		t.Fatalf("expected no provider targets, got %v", err)
	}
	var starts sync.WaitGroup
	errs := make(chan error, 2)
	for range 2 {
		starts.Go(func() {
			_, err := db.startCampaign(ctx, req, platforms)
			errs <- err
		})
	}
	starts.Wait()
	close(errs)
	for err := range errs {
		requireNoError(t, err)
	}
	campaign, err = db.getCampaign(ctx, campaign.Id)
	requireNoError(t, err)
	if campaign.Status != "running" || campaign.Pending != 2 {
		t.Fatalf("expected 2 pending jobs, got %+v", campaign)
	}

	first, err := db.claim(ctx)
	requireNoError(t, err)
	_, err = db.pool.Exec(ctx, "UPDATE deliveries SET lease_until=now() WHERE id=$1", first.id)
	requireNoError(t, err)
	reclaimed, err := db.claim(ctx)
	requireNoError(t, err)
	if reclaimed.id != first.id || reclaimed.lease == first.lease || reclaimed.attempts != 2 {
		t.Fatalf("expected renewed lease for the same job, got %+v", reclaimed)
	}
	requireNoError(t, db.settle(ctx, first, "failed", "stale_worker", now, false))
	requireNoError(t, db.settle(ctx, reclaimed, "accepted", "", now, false))
	_, err = db.setPreference(ctx, 10, false, now.Add(time.Second))
	requireNoError(t, err)
	second, err := db.claim(ctx)
	requireNoError(t, err)
	if second.push.token != "" {
		t.Fatal("disabled preference still eligible for delivery")
	}
	requireNoError(t, worker{db: db}.deliver(ctx, second))
	campaign, err = db.startCampaign(ctx, req, platforms)
	requireNoError(t, err)
	if campaign.Status != "completed" || campaign.Accepted != 1 || campaign.Skipped != 1 ||
		campaign.Pending != 0 || campaign.Failed != 0 {
		t.Fatalf("unexpected result after recovery: %+v", campaign)
	}
}

func TestStoreRevocationFencesDelayedCalls(t *testing.T) {
	ctx, db := testDatabase(t)
	first := time.Now().Truncate(time.Microsecond).Add(-time.Hour)
	revoke := first.Add(time.Minute)
	second := revoke.Add(time.Minute)
	register(t, ctx, db, 10, "device", "token-one", first)
	requireNoError(t, db.removeDevice(ctx, 10, "device", revoke))
	register(t, ctx, db, 10, "device", "token-one", first)
	var count int
	requireNoError(t, db.pool.QueryRow(ctx, "SELECT count(*) FROM devices").Scan(&count))
	if count != 0 {
		t.Fatal("a delayed device registration resurrected a revoked binding")
	}
	register(t, ctx, db, 20, "device", "token-two", second)
	requireNoError(t, db.removeAccount(ctx, 10, revoke))
	requireNoError(t, db.removeDevice(ctx, 20, "device", revoke))
	var account int64
	requireNoError(t, db.pool.QueryRow(ctx, "SELECT account_id FROM devices").Scan(&account))
	if account != 20 {
		t.Fatalf("expected current account 20, got %d", account)
	}
	old, err := db.setPreference(ctx, 10, true, first)
	requireNoError(t, err)
	if old.Enabled {
		t.Fatal("a delayed preference write resurrected a revoked account consent")
	}
	current, err := db.setPreference(ctx, 10, true, second)
	requireNoError(t, err)
	if !current.Enabled {
		t.Fatal("an explicit newer preference was rejected")
	}
}

func TestStoreRegistrationKeepsNewestLogin(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	for _, tt := range []struct {
		name             string
		lastInstallation string
		lastToken        string
	}{
		{name: "same-installation", lastInstallation: "current", lastToken: "stale-token"},
		{name: "same-provider-token", lastInstallation: "different", lastToken: "shared-token"},
		{name: "displaced-installation", lastInstallation: "previous", lastToken: "stale-token"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			prefix := tt.name + "-"
			register := func(account, generation int64, installation, token string, when time.Time) {
				t.Helper()
				requireNoError(t, db.upsertDevice(ctx, &pb.UpsertDeviceRequest{
					AccountId: account, LoginGeneration: generation, InstallationId: prefix + installation,
					Platform: "ios", Environment: "production", Token: prefix + token, OsAllowed: true,
				}, when))
			}
			register(10, 100, "previous", "shared-token", now.Add(time.Minute))
			register(20, 200, "current", "shared-token", now)
			register(10, 100, tt.lastInstallation, tt.lastToken, now.Add(2*time.Minute))
			var account int64
			var token string
			requireNoError(t, db.pool.QueryRow(ctx, `
				SELECT account_id, token FROM devices WHERE installation_id=$1 AND active`, prefix+"current",
			).Scan(&account, &token))
			if account != 20 || token != prefix+"shared-token" {
				t.Fatalf("expected latest account and token, got %d and %q", account, token)
			}
			var previousActive bool
			requireNoError(t, db.pool.QueryRow(ctx, `
				SELECT active FROM devices WHERE installation_id=$1`, prefix+"previous",
			).Scan(&previousActive))
			if previousActive {
				t.Fatal("an older login reactivated the displaced installation")
			}
		})
	}
}

func TestStoreTestSendDoesNotAffectCampaignStats(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	_, err := db.setPreference(ctx, 10, true, now)
	requireNoError(t, err)
	register(t, ctx, db, 10, "device", "token", now)
	campaign, err := db.saveCampaign(ctx, &pb.SaveCampaignRequest{
		AdminId: 99, Title: "Прежний текст", Body: "Каталог", DeepLink: "/catalog",
	}, now.Add(time.Hour))
	requireNoError(t, err)
	requireNoError(t, db.enqueueTest(ctx, &pb.SendTestRequest{Id: campaign.Id, AccountId: 10}, []string{"ios"}))
	campaign, err = db.saveCampaign(ctx, &pb.SaveCampaignRequest{
		Id: campaign.Id, AdminId: 99, Title: "Новый текст", Body: "Каталог", DeepLink: "/catalog",
	}, now.Add(time.Hour))
	requireNoError(t, err)
	job, err := db.claim(ctx)
	requireNoError(t, err)
	if !job.push.test || job.push.title != "Прежний текст" || campaign.Status != "draft" || campaign.Pending != 0 {
		t.Fatalf("test send did not preserve the saved snapshot: %+v, %+v", job.push, campaign)
	}
}

func TestStoreInvalidTokenCannotDisableNewRegistration(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	platforms := []string{"ios"}
	_, err := db.setPreference(ctx, 10, true, now)
	requireNoError(t, err)
	register(t, ctx, db, 10, "device", "token-one", now)
	campaign, err := db.saveCampaign(ctx, &pb.SaveCampaignRequest{
		AdminId: 99, Title: "Скидка недели", Body: "Каталог", DeepLink: "/catalog",
	}, now.Add(time.Hour))
	requireNoError(t, err)
	requireNoError(t, db.enqueueTest(ctx, &pb.SendTestRequest{Id: campaign.Id, AccountId: 10}, platforms))
	stale, err := db.claim(ctx)
	requireNoError(t, err)

	register(t, ctx, db, 10, "device", "token-two", now.Add(time.Second))
	requireNoError(t, db.settle(ctx, stale, "failed", "UNREGISTERED", now, true))
	audience, err := db.audience(ctx, platforms)
	requireNoError(t, err)
	if audience.ReachableAccounts != 1 {
		t.Fatal("late rejection disabled a newer registration")
	}

	requireNoError(t, db.enqueueTest(ctx, &pb.SendTestRequest{Id: campaign.Id, AccountId: 10}, platforms))
	current, err := db.claim(ctx)
	requireNoError(t, err)
	requireNoError(t, db.settle(ctx, current, "failed", "UNREGISTERED", now, true))
	audience, err = db.audience(ctx, platforms)
	requireNoError(t, err)
	if audience.ReachableAccounts != 0 || audience.OsAllowedAccounts != 0 {
		t.Fatal("the current rejected registration must become inactive")
	}

	register(t, ctx, db, 10, "device", "token-three", now.Add(2*time.Second))
	audience, err = db.audience(ctx, platforms)
	requireNoError(t, err)
	if audience.ReachableAccounts != 1 || audience.OsAllowedAccounts != 1 {
		t.Fatal("new registration did not reactivate the device")
	}
}
