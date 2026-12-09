package main

import (
	"testing"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func TestCategoryAndMasterSettingsControlPushDelivery(t *testing.T) {
	ctx, db := testDatabase(t)
	srv := server{db: db, platforms: []string{"ios"}}
	now := time.Now().Truncate(time.Microsecond)
	const account = 41
	register(t, ctx, db, account, "device", "device-token", now)
	_, err := srv.SetPreference(ctx, &pb.SetPreferenceRequest{
		AccountId: account, Enabled: true, UpdatedAt: dateString(now),
	})
	requireNoError(t, err)

	photo := &pb.SendAccountPushRequest{
		AccountId: account, CategoryId: photoCategory, Title: "Photo", Body: "Ready",
		RequestId: "cb32031b-3659-4265-a61c-a2c7dc3963a2",
	}
	_, err = srv.SendAccountPush(ctx, photo)
	requireNoError(t, err)

	disabled := false
	prefs, err := srv.UpdatePreferences(ctx, &pb.UpdatePreferencesRequest{
		AccountId: account, Categories: map[string]bool{campaignCategory: false, photoCategory: false},
		UpdatedAt: dateString(now.Add(time.Second)),
	})
	requireNoError(t, err)
	if !prefs.Enabled || prefs.Categories[campaignCategory] || prefs.Categories[photoCategory] || !prefs.Categories[orderCategory] {
		t.Fatalf("unexpected settings after category update: %v", prefs)
	}
	audience, err := srv.GetAudience(ctx, &pb.Empty{})
	requireNoError(t, err)
	if audience.ReachableAccounts != 0 || audience.ReachableDevices != 0 {
		t.Fatalf("campaign audience includes an opted-out account: %v", audience)
	}
	job, err := db.claim(ctx)
	requireNoError(t, err)
	if job.push.token != "" || job.push.eventType() != photoCategory {
		t.Fatal("a photo push queued before the opt-out is still deliverable or lost its category")
	}
	requireNoError(t, db.settle(ctx, job, "skipped", "", now, false))

	order := &pb.SendAccountPushRequest{
		AccountId: account, CategoryId: orderCategory, Title: "Order", Body: "Updated",
		RequestId: "7bb1f83e-86fa-4f4a-9acc-bc667bc42c41",
	}
	prefs, err = srv.UpdatePreferences(ctx, &pb.UpdatePreferencesRequest{
		AccountId: account, Enabled: &disabled, UpdatedAt: dateString(now.Add(2 * time.Second)),
	})
	requireNoError(t, err)
	if prefs.Enabled || !prefs.Categories[orderCategory] {
		t.Fatalf("master switch changed category settings: %v", prefs)
	}
	if _, err := srv.SendAccountPush(ctx, order); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("send with master switch disabled: %v", err)
	}

	prefs, err = srv.SetPreference(ctx, &pb.SetPreferenceRequest{
		AccountId: account, Enabled: true, UpdatedAt: dateString(now.Add(3 * time.Second)),
	})
	requireNoError(t, err)
	if !prefs.Enabled || prefs.Categories[campaignCategory] || prefs.Categories[photoCategory] || !prefs.Categories[orderCategory] {
		t.Fatalf("master switch did not preserve settings: %v", prefs)
	}
	_, err = srv.SendAccountPush(ctx, order)
	requireNoError(t, err)
	job, err = db.claim(ctx)
	requireNoError(t, err)
	if job.push.token != "device-token" || job.push.eventType() != orderCategory {
		t.Fatal("order push should be deliverable after re-enabling notifications")
	}
}

func TestCategoryPreferenceUpdatesAreOrderedIndependently(t *testing.T) {
	ctx, db := testDatabase(t)
	now := time.Now().Truncate(time.Microsecond)
	_, err := db.updatePreferences(ctx, 42, nil, map[string]bool{photoCategory: false}, now.Add(time.Second))
	requireNoError(t, err)
	prefs, err := db.updatePreferences(ctx, 42, nil,
		map[string]bool{photoCategory: true, orderCategory: false}, now)
	requireNoError(t, err)
	if prefs.Categories[photoCategory] || prefs.Categories[orderCategory] {
		t.Fatalf("stale update changed a newer category choice or dropped a different category: %v", prefs)
	}
	requireNoError(t, db.removeAccount(ctx, 42, now.Add(2*time.Second)))
	prefs, err = db.updatePreferences(ctx, 42, nil, map[string]bool{orderCategory: false}, now)
	requireNoError(t, err)
	if !prefs.Categories[orderCategory] || !prefs.Categories[photoCategory] {
		t.Fatalf("revoked account preferences were recreated: %v", prefs)
	}
}
