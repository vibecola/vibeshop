package main

import (
	"encoding/base64"
	"errors"
	"testing"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func TestInitialRegistrationRetryRecoversTheSameInstallation(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	srv := server{db: db, platforms: []string{"ios"}}
	pushToken, enabled := "retry-provider-token", true
	req := &pb.RegisterInstallationRequest{
		Platform: "ios", Token: &pushToken, OsAllowed: &enabled, Consent: &enabled,
		RegisteredAt: dateString(now), RegistrationKey: base64.RawURLEncoding.EncodeToString(make([]byte, 32)),
	}
	first, err := srv.RegisterInstallation(ctx, req)
	requireNoError(t, err)
	req.RegisteredAt = dateString(now.Add(time.Second))
	retry, err := srv.RegisterInstallation(ctx, req)
	requireNoError(t, err)
	if first.InstallationToken == "" || retry.InstallationToken != first.InstallationToken {
		t.Fatal("retry returned a different installation credential")
	}
	totals, err := db.audience(ctx, srv.platforms)
	requireNoError(t, err)
	if totals.GuestReachableInstallations != 1 {
		t.Fatalf("retry changed the number of registered installations: %v", totals)
	}

	req.AccountId, req.LoginGeneration, req.SessionDeviceId = 41, 5, "session-device"
	if _, err := srv.RegisterInstallation(ctx, req); status.Code(err) != codes.Aborted {
		t.Fatalf("different account could reuse the first registration: %v", err)
	}
	req.AccountId, req.LoginGeneration, req.SessionDeviceId = 0, 0, ""
	req.Consent = new(bool)
	if _, err := srv.RegisterInstallation(ctx, req); status.Code(err) != codes.Aborted {
		t.Fatalf("changed request could reuse the first registration: %v", err)
	}
	req.Consent = &enabled

	updated, err := srv.RegisterInstallation(ctx, &pb.RegisterInstallationRequest{
		InstallationToken: first.InstallationToken, RegisteredAt: dateString(now.Add(2 * time.Second)),
	})
	requireNoError(t, err)
	if updated.InstallationToken != "" {
		t.Fatal("an installation update issued a new credential")
	}
	req.RegisteredAt = dateString(now.Add(3 * time.Second))
	if _, err := srv.RegisterInstallation(ctx, req); status.Code(err) != codes.Aborted {
		t.Fatalf("confirmed registration could still issue a credential: %v", err)
	}
}

func TestGuestConsentAndAccountPushLifecycle(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	srv := server{db: db, platforms: []string{"ios"}}
	pushToken, enabled := "guest-provider-token", true
	guest := &pb.RegisterInstallationRequest{
		Platform: "ios", Token: &pushToken, OsAllowed: &enabled, RegisteredAt: dateString(now),
	}
	first, err := srv.RegisterInstallation(ctx, guest)
	requireNoError(t, err)
	if len(first.InstallationToken) != 43 {
		t.Fatal("expected a new installation credential")
	}
	checkAudience := func(accounts, guests, devices int32) {
		t.Helper()
		totals, err := db.audience(ctx, srv.platforms)
		requireNoError(t, err)
		if totals.ReachableAccounts != accounts || totals.GuestReachableInstallations != guests || totals.ReachableDevices != devices {
			t.Fatalf("unexpected audience: %v", totals)
		}
	}
	checkAudience(0, 0, 0)
	guest.RegisteredAt = dateString(now.Add(time.Second))
	consent := true
	guest.Consent = &consent
	if _, err := srv.RegisterInstallation(ctx, guest); status.Code(err) != codes.AlreadyExists {
		t.Fatalf("creation of another installation with the same provider token: %v", err)
	}
	guest.InstallationToken = first.InstallationToken
	guest.Platform, guest.Token, guest.OsAllowed = "", nil, nil
	updated, err := srv.RegisterInstallation(ctx, guest)
	requireNoError(t, err)
	if updated.InstallationToken != "" {
		t.Fatal("a credential was re-issued")
	}
	checkAudience(0, 1, 1)

	campaign, err := srv.SaveCampaign(ctx, &pb.SaveCampaignRequest{
		AdminId: 99, Title: "Promo", Body: "Details", DeepLink: "/p/example",
		ExpiresAt: dateString(now.Add(time.Hour)),
	})
	requireNoError(t, err)
	campaign, err = srv.StartCampaign(ctx, &pb.CampaignAction{Id: campaign.Id, AdminId: 99})
	requireNoError(t, err)
	if campaign.Pending != 1 {
		t.Fatalf("broadcast did not include guest: %v", campaign)
	}
	job, err := db.claim(ctx)
	requireNoError(t, err)
	if job.push.token != pushToken || job.push.eventType() != "campaign" {
		t.Fatalf("unexpected broadcast delivery: %v", job.push.eventType())
	}
	requireNoError(t, db.settle(ctx, job, "accepted", "", now, false))

	push := &pb.SendAccountPushRequest{
		AdminId: 99, AccountId: 41, RequestId: "aa1649b7-6306-44ca-aecc-3e344fe0d4c7",
		Title: "Photo", Body: "Ready",
	}
	if _, err := srv.SendAccountPush(ctx, push); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("guest shouldn't be eligible for personal pushes: %v", err)
	}
	guest.AccountId, guest.LoginGeneration = 41, 5
	guest.SessionDeviceId, guest.Platform = "session-device", "android"
	guest.Consent = nil
	guest.RegisteredAt = dateString(now.Add(2 * time.Second))
	if _, err := srv.RegisterInstallation(ctx, guest); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("installation bound to a session of another platform: %v", err)
	}
	guest.Platform = "ios"
	_, err = srv.RegisterInstallation(ctx, guest)
	requireNoError(t, err)
	checkAudience(1, 0, 1)

	_, err = db.setPreference(ctx, 42, true, now)
	requireNoError(t, err)
	register(t, ctx, db, 42, "other-account", "another-token", now)
	direct, err := srv.SendAccountPush(ctx, push)
	requireNoError(t, err)
	repeat, err := srv.SendAccountPush(ctx, push)
	requireNoError(t, err)
	if direct.Id != repeat.Id || repeat.Pending != 1 || repeat.TargetAccountId != 41 {
		t.Fatalf("direct push did not target exactly one device idempotently: %v", repeat)
	}
	job, err = db.claim(ctx)
	requireNoError(t, err)
	if job.push.token != pushToken || job.push.eventType() != "account_push" || job.push.title != "Photo" {
		t.Fatal("direct push did not contain the intended recipient and payload")
	}
	if _, err = db.claim(ctx); !errors.Is(err, pgx.ErrNoRows) {
		t.Fatalf("additional delivery claimed: %v", err)
	}
	guest.SessionDeviceId, guest.LoginGeneration = "new-session-device", 6
	guest.RegisteredAt = dateString(now.Add(3 * time.Second))
	_, err = srv.RegisterInstallation(ctx, guest)
	requireNoError(t, err)
	requireNoError(t, db.removeDevice(ctx, 41, "session-device", now.Add(4*time.Second)))
	checkAudience(2, 0, 2)

	requireNoError(t, db.removeDevice(ctx, 41, guest.SessionDeviceId, now.Add(5*time.Second)))
	checkAudience(1, 1, 2)

	push.RequestId = "4611cdba-d66a-4a05-aac3-ea4fe6906eaf"
	if _, err = srv.SendAccountPush(ctx, push); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("direct delivery remained possible after logout: %v", err)
	}
	guest.AccountId, guest.LoginGeneration = 0, 0
	guest.SessionDeviceId, guest.Platform = "", ""
	guest.Consent = new(bool)
	guest.RegisteredAt = dateString(now.Add(6 * time.Second))
	_, err = srv.RegisterInstallation(ctx, guest)
	requireNoError(t, err)
	checkAudience(1, 0, 1)
}
