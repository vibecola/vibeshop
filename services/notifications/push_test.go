package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"io"
	"math/big"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type testRoundTripper func(*http.Request) (*http.Response, error)

func (transport testRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	return transport(req)
}

func TestAPNSSignsAndSendsToSandbox(t *testing.T) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	provider := &apnsProvider{team: "team", keyID: "key", topic: "app.erablaga", privateKey: key}
	provider.client = &http.Client{Transport: testRoundTripper(func(req *http.Request) (*http.Response, error) {
		if req.URL.Host != "api.sandbox.push.apple.com" || req.URL.Path != "/3/device/device-token" {
			t.Errorf("unexpected request URL %s", req.URL)
		}
		if req.Header.Get("apns-topic") != "app.erablaga" ||
			req.Header.Get("apns-push-type") != "alert" || req.Header.Get("apns-collapse-id") != "campaign:42" {
			t.Errorf("incorrect APNs routing headers %+v", req.Header)
		}
		parts := strings.Split(strings.TrimPrefix(req.Header.Get("Authorization"), "bearer "), ".")
		if len(parts) != 3 {
			t.Fatal("provider authentication must use a signed JWT")
		}
		sig, err := base64.RawURLEncoding.DecodeString(parts[2])
		if err != nil || len(sig) != 64 {
			t.Fatal("invalid ES256 signature")
		}
		hash := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
		if !ecdsa.Verify(&key.PublicKey, hash[:], new(big.Int).SetBytes(sig[:32]), new(big.Int).SetBytes(sig[32:])) {
			t.Error("signature does not match APNs request token")
		}
		return &http.Response{StatusCode: http.StatusGone, Body: io.NopCloser(strings.NewReader(`{"reason":"Unregistered"}`))}, nil
	})}
	result := provider.send(t.Context(), pushMessage{
		token: "device-token", campaignID: 42, title: "Скидка недели",
		body: "Открыть каталог", deepLink: "/catalog", expiresAt: time.Now().Add(time.Hour), environment: "sandbox",
	})
	if !result.invalidToken || result.retry || result.accepted {
		t.Errorf("unexpected result %+v", result)
	}
}

func TestFCMSendsCampaignAndClassifiesUnregistered(t *testing.T) {
	endpoint := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/v1/projects/test/messages:send" {
			t.Errorf("unexpected request %s %s", r.Method, r.URL.Path)
		}
		var payload struct {
			Message struct {
				Token        string
				Data         map[string]string
				Notification map[string]string
			}
		}
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Error(err)
		}
		if payload.Message.Token != "device-token" || payload.Message.Data["campaign_id"] != "42" ||
			payload.Message.Data["deep_link"] != "/catalog" || payload.Message.Data["type"] != "campaign" ||
			payload.Message.Notification["title"] != "Скидка недели" ||
			payload.Message.Notification["body"] != "Открыть каталог" {
			t.Errorf("unexpected payload %+v", payload)
		}
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"error":{"details":[{"errorCode":"UNREGISTERED"}]}}`))
	}))
	defer endpoint.Close()

	provider := &fcmProvider{client: endpoint.Client(), project: "test", baseURL: endpoint.URL}
	result := provider.send(context.Background(), pushMessage{
		token: "device-token", campaignID: 42, title: "Скидка недели",
		body: "Открыть каталог", deepLink: "/catalog", expiresAt: time.Now().Add(time.Hour),
	})
	if !result.invalidToken || result.retry || result.accepted {
		t.Errorf("unexpected result %+v", result)
	}
}

func TestAPNSKeepsTokensThatFailEnvironmentOrTopicChecks(t *testing.T) {
	for _, reason := range []string{"BadDeviceToken", "DeviceTokenNotForTopic"} {
		t.Run(reason, func(t *testing.T) {
			key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
			requireNoError(t, err)
			provider := &apnsProvider{privateKey: key}
			provider.client = &http.Client{Transport: testRoundTripper(func(*http.Request) (*http.Response, error) {
				body, err := json.Marshal(map[string]string{"reason": reason})
				requireNoError(t, err)
				return &http.Response{StatusCode: http.StatusBadRequest, Body: io.NopCloser(strings.NewReader(string(body)))}, nil
			})}
			got := provider.send(t.Context(), pushMessage{token: "device-token", expiresAt: time.Now().Add(time.Hour)})
			if got.code != reason || got.invalidToken || got.retry || got.accepted {
				t.Fatalf("APNs routing error should retain the token and its reason: %+v", got)
			}
		})
	}
}

func TestFCMDisablesOnlyTokensIdentifiedByTheProvider(t *testing.T) {
	for _, test := range []struct {
		name    string
		status  int
		body    string
		code    string
		invalid bool
	}{
		{
			name: "invalid payload", status: http.StatusBadRequest,
			body: `{"error":{"status":"INVALID_ARGUMENT","details":[{"@type":"type.googleapis.com/google.rpc.BadRequest","fieldViolations":[{"field":"message.data[0].value"}]}]}}`,
			code: "http_400",
		},
		{
			name: "ambiguous FCM error", status: http.StatusBadRequest,
			body: `{"error":{"status":"INVALID_ARGUMENT","details":[{"@type":"type.googleapis.com/google.firebase.fcm.v1.FcmError","errorCode":"INVALID_ARGUMENT"}]}}`,
			code: "http_400",
		},
		{
			name: "invalid token field", status: http.StatusBadRequest,
			body: `{"error":{"status":"INVALID_ARGUMENT","details":[{"@type":"type.googleapis.com/google.rpc.BadRequest","fieldViolations":[{"field":"message.token"}]}]}}`,
			code: "invalid_fcm_token", invalid: true,
		},
		{
			name: "sender mismatch", status: http.StatusForbidden,
			body: `{"error":{"status":"PERMISSION_DENIED","details":[{"@type":"type.googleapis.com/google.firebase.fcm.v1.FcmError","errorCode":"SENDER_ID_MISMATCH"}]}}`,
			code: "SENDER_ID_MISMATCH",
		},
	} {
		t.Run(test.name, func(t *testing.T) {
			endpoint := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.WriteHeader(test.status)
				_, _ = io.WriteString(w, test.body)
			}))
			defer endpoint.Close()
			provider := &fcmProvider{client: endpoint.Client(), project: "test", baseURL: endpoint.URL}
			got := provider.send(t.Context(), pushMessage{token: "device-token", expiresAt: time.Now().Add(time.Hour)})
			if got.code != test.code || got.invalidToken != test.invalid || got.retry || got.accepted {
				t.Fatalf("unexpected FCM result: %+v", got)
			}
		})
	}
}

func TestPushRetriesHonorProviderDelay(t *testing.T) {
	now := time.Now()
	result := classifyPush(http.StatusTooManyRequests, "60", now)
	if !result.retry || result.retryAfter != time.Minute {
		t.Errorf("unexpected result %+v", result)
	}
	if result := classifyPush(http.StatusUnauthorized, "", now); result.retry || result.invalidToken {
		t.Errorf("credentials error must leave the token active: %+v", result)
	}
}

func TestCampaignLinkNormalizesSupportedAppDestinations(t *testing.T) {
	for _, link := range []string{"//example.com", "javascript:alert(1)", "https://example.com/p/1",
		"/\\example.com", "/catalog", "/p/", "/p/%2e%2e/catalog"} {
		if got := normalizeDeepLink(link); got != "" {
			t.Errorf("unsupported link accepted: %q -> %q", link, got)
		}
	}
	for _, link := range []string{"/p/example?utm_source=push", "https://erablaga.ru/p/example?utm_source=push"} {
		const want = "https://erablaga.ru/p/example?utm_source=push"
		if got := normalizeDeepLink(link); got != want {
			t.Errorf("normalizeDeepLink(%q) = %q, want %q", link, got, want)
		}
	}
}
