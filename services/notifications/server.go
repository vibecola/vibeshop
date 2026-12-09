package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"time"
	"unicode/utf8"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgtype"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type server struct {
	pb.UnimplementedNotificationsServer
	db           store
	platforms    []string
	testAccounts map[int64]bool
	wake         chan<- struct{}
}

func rpcError(err error) error {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, errNotFound):
		return status.Error(codes.NotFound, err.Error())
	case errors.Is(err, errRequestConflict):
		return status.Error(codes.AlreadyExists, err.Error())
	case errors.Is(err, errInstallationConflict):
		return status.Error(codes.AlreadyExists, err.Error())
	case errors.Is(err, errRegistrationKeyReused), errors.Is(err, errRegistrationKeyConfirmed):
		return status.Error(codes.Aborted, err.Error())
	case errors.Is(err, errInstallationCredential):
		return status.Error(codes.PermissionDenied, err.Error())
	case errors.Is(err, errInstallationEnvironment):
		return status.Error(codes.InvalidArgument, err.Error())
	case errors.Is(err, errAlreadyStarted), errors.Is(err, errCampaignEnded), errors.Is(err, errNoRecipients),
		errors.Is(err, errStaleRegistration):
		return status.Error(codes.FailedPrecondition, err.Error())
	case errors.Is(err, context.Canceled), errors.Is(err, context.DeadlineExceeded):
		return status.FromContextError(err).Err()
	default:
		// Avoid printing provider tokens and payloads from database diagnostics.
		logStorageError("notification storage operation failed", err)
		return status.Error(codes.Unavailable, "сервис уведомлений временно недоступен")
	}
}

func logStorageError(message string, err error, args ...any) {
	var databaseError *pgconn.PgError
	if errors.As(err, &databaseError) {
		slog.Error(message, append(args, "sql_state", databaseError.Code)...)
		return
	}
	slog.Error(message, append(args, "type", fmt.Sprintf("%T", err))...)
}

func invalidRequest() error {
	return status.Error(codes.InvalidArgument, "некорректный запрос")
}

func lifecycleTime(raw string) (time.Time, error) {
	value, err := time.Parse(time.RFC3339Nano, raw)
	if err != nil {
		return time.Time{}, invalidRequest()
	}
	return value, nil
}

func validInstallationID(id string) bool {
	if len(id) == 0 || len(id) > 128 {
		return false
	}
	for _, char := range id {
		if !(char >= 'a' && char <= 'z' || char >= 'A' && char <= 'Z' ||
			char >= '0' && char <= '9' || char == '_' || char == '-') {
			return false
		}
	}
	return true
}

func (srv *server) GetPreference(ctx context.Context, req *pb.Account) (*pb.Preference, error) {
	if req.AccountId <= 0 {
		return nil, invalidRequest()
	}
	response, err := srv.db.preference(ctx, req.AccountId)
	return response, rpcError(err)
}

func (srv *server) SetPreference(ctx context.Context, req *pb.SetPreferenceRequest) (*pb.Preference, error) {
	updatedAt, err := lifecycleTime(req.UpdatedAt)
	if err != nil || req.AccountId <= 0 {
		return nil, invalidRequest()
	}
	response, err := srv.db.setPreference(ctx, req.AccountId, req.Enabled, updatedAt)
	return response, rpcError(err)
}

func (srv *server) UpdatePreferences(ctx context.Context, req *pb.UpdatePreferencesRequest) (*pb.Preference, error) {
	updatedAt, err := lifecycleTime(req.UpdatedAt)
	if err != nil || req.AccountId <= 0 || (req.Enabled == nil && len(req.Categories) == 0) {
		return nil, invalidRequest()
	}
	for category := range req.Categories {
		if !validCategory(category) {
			return nil, invalidRequest()
		}
	}
	response, err := srv.db.updatePreferences(ctx, req.AccountId, req.Enabled, req.Categories, updatedAt)
	return response, rpcError(err)
}

func (srv *server) UpsertDevice(ctx context.Context, req *pb.UpsertDeviceRequest) (*pb.Empty, error) {
	registeredAt, err := lifecycleTime(req.RegisteredAt)
	if err != nil || req.AccountId <= 0 || req.LoginGeneration <= 0 || !validInstallationID(req.InstallationId) ||
		(req.Platform != "ios" && req.Platform != "android") ||
		(req.Environment != "sandbox" && req.Environment != "production") ||
		len(req.Token) > 4096 || strings.ContainsAny(req.Token, " \t\r\n\x00") {
		return nil, invalidRequest()
	}
	return &pb.Empty{}, rpcError(srv.db.upsertDevice(ctx, req, registeredAt))
}

func (srv *server) RegisterInstallation(ctx context.Context, req *pb.RegisterInstallationRequest) (*pb.InstallationRegistration, error) {
	observedAt, err := lifecycleTime(req.RegisteredAt)
	token, environment := req.GetToken(), req.GetEnvironment()
	if err != nil || req.AccountId < 0 || req.LoginGeneration < 0 ||
		(req.AccountId == 0) != (req.LoginGeneration == 0) ||
		(req.AccountId > 0 && (!validInstallationID(req.SessionDeviceId) || req.Platform == "")) ||
		(req.AccountId == 0 && req.SessionDeviceId != "") ||
		(req.Platform != "" && req.Platform != "ios" && req.Platform != "android") ||
		(req.Environment != nil && environment != "production" && environment != "sandbox") ||
		(req.InstallationToken == "" && (req.Platform == "" || req.OsAllowed == nil)) ||
		(req.InstallationToken != "" && len(req.InstallationToken) != 43) ||
		len(token) > 4096 || strings.ContainsAny(token, " \t\r\n\x00") {
		return nil, invalidRequest()
	}
	var recovery *installationRecovery
	if req.RegistrationKey != "" {
		recovery, err = newInstallationRecovery(req)
		if err != nil {
			return nil, err
		}
	}
	installationToken, err := srv.db.registerInstallation(ctx, req, observedAt, recovery)
	if err != nil {
		var errorCode string
		switch {
		case errors.Is(err, errInstallationConflict):
			errorCode = "push_token_in_use"
		case errors.Is(err, errStaleRegistration):
			errorCode = "registration_stale"
		case errors.Is(err, errRegistrationKeyReused):
			errorCode = "registration_key_mismatch"
		case errors.Is(err, errRegistrationKeyConfirmed):
			errorCode = "registration_key_confirmed"
		}
		if errorCode != "" {
			_ = grpc.SetTrailer(ctx, metadata.Pairs("x-error-code", errorCode))
		}
		return nil, rpcError(err)
	}
	return &pb.InstallationRegistration{InstallationToken: installationToken}, nil
}

func (srv *server) RemoveDevice(ctx context.Context, req *pb.RemoveDeviceRequest) (*pb.Empty, error) {
	revokedAt, err := lifecycleTime(req.RevokedAt)
	if err != nil || req.AccountId <= 0 || !validInstallationID(req.InstallationId) {
		return nil, invalidRequest()
	}
	return &pb.Empty{}, rpcError(srv.db.removeDevice(ctx, req.AccountId, req.InstallationId, revokedAt))
}

func (srv *server) RemoveAccount(ctx context.Context, req *pb.Account) (*pb.Empty, error) {
	revokedAt, err := lifecycleTime(req.RevokedAt)
	if err != nil || req.AccountId <= 0 {
		return nil, invalidRequest()
	}
	return &pb.Empty{}, rpcError(srv.db.removeAccount(ctx, req.AccountId, revokedAt))
}

func (srv *server) GetAudience(ctx context.Context, _ *pb.Empty) (*pb.Audience, error) {
	response, err := srv.db.audience(ctx, srv.platforms)
	return response, rpcError(err)
}

func (srv *server) ListCampaigns(ctx context.Context, _ *pb.Empty) (*pb.CampaignList, error) {
	campaigns, err := srv.db.listCampaigns(ctx)
	return &pb.CampaignList{Campaigns: campaigns}, rpcError(err)
}

func (srv *server) GetCampaign(ctx context.Context, req *pb.CampaignKey) (*pb.Campaign, error) {
	if req.Id <= 0 {
		return nil, invalidRequest()
	}
	campaign, err := srv.db.getCampaign(ctx, req.Id)
	return campaign, rpcError(err)
}

func (srv *server) SaveCampaign(ctx context.Context, req *pb.SaveCampaignRequest) (*pb.Campaign, error) {
	title, body := strings.TrimSpace(req.Title), strings.TrimSpace(req.Body)
	link := strings.TrimSpace(req.DeepLink)
	expires, err := time.Parse(time.RFC3339Nano, req.ExpiresAt)
	if req.Id < 0 || req.AdminId <= 0 || !validPushContent(title, body, link) {
		return nil, invalidRequest()
	}
	link = normalizeDeepLink(link)
	if link == "" {
		return nil, status.Error(codes.InvalidArgument, "укажите ссылку на поддерживаемый экран приложения")
	}
	if err != nil || !expires.After(time.Now()) {
		return nil, status.Error(codes.InvalidArgument, "укажите срок действия выпуска в будущем")
	}
	campaign, err := srv.db.saveCampaign(ctx, &pb.SaveCampaignRequest{
		Id: req.Id, AdminId: req.AdminId, Title: title, Body: body, DeepLink: link,
	}, expires)
	return campaign, rpcError(err)
}

func validPushContent(title, body, link string) bool {
	return title != "" && body != "" &&
		utf8.RuneCountInString(title) <= 100 && utf8.RuneCountInString(body) <= 360 &&
		!strings.ContainsRune(title+body, 0) && utf8.RuneCountInString(link) <= 512
}

func (srv *server) SendAccountPush(ctx context.Context, req *pb.SendAccountPushRequest) (*pb.Campaign, error) {
	title, body, link := strings.TrimSpace(req.Title), strings.TrimSpace(req.Body), strings.TrimSpace(req.DeepLink)
	category := req.CategoryId
	if category == "" {
		category = campaignCategory
	}
	var requestID pgtype.UUID
	if req.AdminId < 0 || (req.AdminId == 0 && category == campaignCategory) ||
		req.AccountId <= 0 || !validCategory(category) || !validPushContent(title, body, link) ||
		requestID.Scan(req.RequestId) != nil || !requestID.Valid {
		return nil, invalidRequest()
	}
	if link != "" {
		link = normalizeDeepLink(link)
		if link == "" {
			return nil, status.Error(codes.InvalidArgument, "укажите ссылку на поддерживаемый экран приложения")
		}
	}
	campaign, err := srv.db.sendAccountPush(ctx, &pb.SendAccountPushRequest{
		AdminId: req.AdminId, AccountId: req.AccountId, Title: title, Body: body, DeepLink: link, CategoryId: category,
	}, requestID, srv.platforms)
	if err == nil {
		srv.wakeWorker()
	}
	return campaign, rpcError(err)
}

func (srv *server) StartCampaign(ctx context.Context, req *pb.CampaignAction) (*pb.Campaign, error) {
	if req.Id <= 0 || req.AdminId <= 0 {
		return nil, invalidRequest()
	}
	campaign, err := srv.db.startCampaign(ctx, req, srv.platforms)
	if err == nil {
		srv.wakeWorker()
	}
	return campaign, rpcError(err)
}

func (srv *server) SendTest(ctx context.Context, req *pb.SendTestRequest) (*pb.Empty, error) {
	if req.Id <= 0 || req.AdminId <= 0 || req.AccountId <= 0 {
		return nil, invalidRequest()
	}
	if !srv.testAccounts[req.AccountId] {
		return nil, status.Error(codes.PermissionDenied, "аккаунт не настроен для тестовых отправок")
	}
	if err := srv.db.enqueueTest(ctx, req, srv.platforms); err != nil {
		return nil, rpcError(err)
	}
	srv.wakeWorker()
	return &pb.Empty{}, nil
}

func (srv *server) wakeWorker() {
	select {
	case srv.wake <- struct{}{}:
	default:
	}
}
