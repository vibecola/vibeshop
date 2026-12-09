package main

import (
	"context"
	"crypto/subtle"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	pb "buildshop/notifications/gen/notificationsv1"
	"github.com/jackc/pgx/v5/pgxpool"
	"golang.org/x/oauth2"
	"golang.org/x/oauth2/google"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

func main() {
	if err := run(); err != nil {
		slog.Error("notifications stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	args := os.Args[1:]
	if len(args) == 1 && args[0] == "health" {
		return checkHealth(ctx)
	}
	if len(args) != 0 && (len(args) != 1 || args[0] != "migrate") {
		return errors.New("usage: notifications [migrate|health]")
	}
	db, err := connectDB(ctx)
	if err != nil {
		return err
	}
	defer db.pool.Close()
	if len(args) == 1 {
		return db.migrate(ctx)
	}
	return serve(ctx, db)
}

func connectDB(ctx context.Context) (store, error) {
	user, err := configuredSecret("DB_USER")
	if err != nil {
		return store{}, err
	}
	if user == "" {
		return store{}, errors.New("DB_USER or DB_USER_FILE is required")
	}
	password, err := configuredSecret("DB_PASSWORD")
	if err != nil {
		return store{}, err
	}
	dsn := url.URL{
		Scheme: "postgresql",
		User:   url.UserPassword(user, password),
		Host:   net.JoinHostPort(setting("DB_HOST", "127.0.0.1"), setting("DB_PORT", "5432")),
		Path:   "/" + setting("DB_NAME", "notifications"),
		RawQuery: url.Values{
			"sslmode":         {setting("DB_SSLMODE", "disable")},
			"connect_timeout": {"5"},
		}.Encode(),
	}
	pool, err := pgxpool.New(ctx, dsn.String())
	if err != nil {
		return store{}, errors.New("invalid notifications database configuration")
	}
	pingCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if err := pool.Ping(pingCtx); err != nil {
		pool.Close()
		return store{}, fmt.Errorf("connect notifications database: %w", err)
	}
	return store{pool: pool}, nil
}

func serve(parent context.Context, db store) error {
	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	sharedToken, err := configuredSecret("NOTIFICATIONS_TOKEN")
	if err != nil {
		return err
	}
	if sharedToken == "" {
		return errors.New("NOTIFICATIONS_TOKEN or NOTIFICATIONS_TOKEN_FILE is required")
	}
	providers, platforms, err := buildProviders(ctx)
	if err != nil {
		return err
	}
	testAccounts, err := parseTestAccounts()
	if err != nil {
		return err
	}
	listener, err := net.Listen("tcp", setting("GRPC_ADDR", ":50051"))
	if err != nil {
		return err
	}
	defer listener.Close()

	wake := make(chan struct{}, 1)
	healthServer := health.NewServer()
	rpc := grpc.NewServer(grpc.ChainUnaryInterceptor(authenticate(sharedToken), checkDatabaseReadiness(db, healthServer)))
	healthpb.RegisterHealthServer(rpc, healthServer)
	pb.RegisterNotificationsServer(rpc, &server{
		db: db, platforms: platforms, testAccounts: testAccounts, wake: wake,
	})
	healthServer.SetServingStatus(pb.Notifications_ServiceDesc.ServiceName, healthpb.HealthCheckResponse_SERVING)

	workerDone := make(chan struct{})
	go func() {
		defer close(workerDone)
		worker{db: db, providers: providers, wake: wake}.run(ctx)
	}()
	defer func() {
		cancel()
		<-workerDone
	}()
	serverDone := make(chan error, 1)
	go func() { serverDone <- rpc.Serve(listener) }()
	slog.Info("notifications listening", "address", listener.Addr(), "providers", platforms)
	select {
	case err := <-serverDone:
		return err
	case <-ctx.Done():
		healthServer.Shutdown()
	}
	stopDone := make(chan struct{})
	go func() {
		rpc.GracefulStop()
		close(stopDone)
	}()
	select {
	case <-stopDone:
	case <-time.After(5 * time.Second):
		rpc.Stop()
		<-stopDone
	}
	return nil
}

func authenticate(sharedToken string) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		if !strings.HasPrefix(info.FullMethod, "/grpc.health.v1.Health/") {
			tokens := metadata.ValueFromIncomingContext(ctx, "x-notifications-token")
			if len(tokens) != 1 || subtle.ConstantTimeCompare([]byte(tokens[0]), []byte(sharedToken)) != 1 {
				return nil, status.Error(codes.Unauthenticated, "требуется служебная авторизация")
			}
		}
		return handler(ctx, req)
	}
}

func checkDatabaseReadiness(db store, server *health.Server) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		if info.FullMethod == healthpb.Health_Check_FullMethodName {
			checkCtx, cancel := context.WithTimeout(ctx, time.Second)
			defer cancel()
			state := healthpb.HealthCheckResponse_SERVING
			if err := db.pool.Ping(checkCtx); err != nil {
				state = healthpb.HealthCheckResponse_NOT_SERVING
			}
			server.SetServingStatus("", state)
			server.SetServingStatus(pb.Notifications_ServiceDesc.ServiceName, state)
		}
		return handler(ctx, req)
	}
}

func checkHealth(ctx context.Context) error {
	_, port, err := net.SplitHostPort(setting("GRPC_ADDR", ":50051"))
	if err != nil {
		return err
	}
	conn, err := grpc.NewClient(net.JoinHostPort("127.0.0.1", port), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		return err
	}
	defer conn.Close()
	callCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	response, err := healthpb.NewHealthClient(conn).Check(callCtx, &healthpb.HealthCheckRequest{
		Service: pb.Notifications_ServiceDesc.ServiceName,
	})
	if err != nil {
		return err
	}
	if response.Status != healthpb.HealthCheckResponse_SERVING {
		return errors.New("notifications is not ready")
	}
	return nil
}

func parseTestAccounts() (map[int64]bool, error) {
	accounts := map[int64]bool{}
	for entry := range strings.SplitSeq(os.Getenv("NOTIFICATIONS_TEST_ACCOUNT_IDS"), ",") {
		entry = strings.TrimSpace(entry)
		if entry == "" {
			continue
		}
		id, err := strconv.ParseInt(entry, 10, 64)
		if err != nil || id <= 0 {
			return nil, errors.New("NOTIFICATIONS_TEST_ACCOUNT_IDS must contain positive account IDs")
		}
		accounts[id] = true
	}
	return accounts, nil
}

func configuredSecret(name string) (string, error) {
	if path := os.Getenv(name + "_FILE"); path != "" {
		data, err := os.ReadFile(path)
		if err != nil {
			return "", fmt.Errorf("read %s_FILE: %w", name, err)
		}
		return strings.TrimRight(string(data), "\r\n"), nil
	}
	return os.Getenv(name), nil
}

func setting(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}

func buildProviders(ctx context.Context) (map[string]pushProvider, []string, error) {
	providers := map[string]pushProvider{}
	platforms := []string{}
	httpClient := &http.Client{Timeout: 8 * time.Second}
	keyFile := os.Getenv("APNS_PRIVATE_KEY_FILE")
	team := os.Getenv("APNS_TEAM_ID")
	keyID := os.Getenv("APNS_KEY_ID")
	topic := os.Getenv("APNS_TOPIC")
	if keyFile != "" || team != "" || keyID != "" || topic != "" {
		if keyFile == "" || team == "" || keyID == "" || topic == "" {
			return nil, nil, errors.New("incomplete APNs configuration")
		}
		data, err := os.ReadFile(keyFile)
		if err != nil {
			return nil, nil, fmt.Errorf("read APNS_PRIVATE_KEY_FILE: %w", err)
		}
		key, err := parseAPNSKey(data)
		if err != nil {
			return nil, nil, err
		}
		providers["ios"] = &apnsProvider{client: httpClient, team: team, keyID: keyID, topic: topic, privateKey: key}
		platforms = append(platforms, "ios")
	}

	fcmFile := os.Getenv("FCM_CREDENTIALS_FILE")
	project := os.Getenv("FCM_PROJECT_ID")
	if fcmFile != "" || project != "" {
		if fcmFile == "" || project == "" {
			return nil, nil, errors.New("incomplete FCM configuration")
		}
		data, err := os.ReadFile(fcmFile)
		if err != nil {
			return nil, nil, fmt.Errorf("read FCM_CREDENTIALS_FILE: %w", err)
		}
		credentials, err := google.JWTConfigFromJSON(data, "https://www.googleapis.com/auth/firebase.messaging")
		if err != nil {
			return nil, nil, errors.New("invalid FCM service account credentials")
		}
		oauthCtx := context.WithValue(ctx, oauth2.HTTPClient, httpClient)
		client := credentials.Client(oauthCtx)
		client.Timeout = 8 * time.Second
		providers["android"] = &fcmProvider{client: client, project: project, baseURL: "https://fcm.googleapis.com"}
		platforms = append(platforms, "android")
	}
	return providers, platforms, nil
}
