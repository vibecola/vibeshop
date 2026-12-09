package main

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"strings"
	"sync"
	"time"
)

type pushMessage struct {
	campaignID  int64
	title       string
	body        string
	deepLink    string
	expiresAt   time.Time
	token       string
	environment string
	test        bool
	accountPush bool
	categoryID  string
}

func (push pushMessage) category() string {
	if push.categoryID == "" {
		return campaignCategory
	}
	return push.categoryID
}

func (push pushMessage) eventType() string {
	if push.accountPush && push.category() == campaignCategory {
		return "account_push"
	}
	return push.category()
}

type pushResult struct {
	accepted     bool
	retry        bool
	invalidToken bool
	retryAfter   time.Duration
	code         string
}

type pushProvider interface {
	send(context.Context, pushMessage) pushResult
}

func normalizeDeepLink(link string) string {
	if strings.ContainsAny(link, "\\\r\n\t") {
		return ""
	}
	parsed, err := url.Parse(link)
	if err != nil || parsed.User != nil || strings.ContainsAny(parsed.Path, "\\\r\n\t") ||
		parsed.Path != path.Clean(parsed.Path) || strings.HasPrefix(link, "//") {
		return ""
	}
	if (parsed.Scheme != "" || parsed.Host != "") &&
		(parsed.Scheme != "https" || !strings.EqualFold(parsed.Host, "erablaga.ru")) {
		return ""
	}
	// Match the destinations registered in the site's universal-links manifest.
	for _, prefix := range []string{"/c/", "/p/", "/i/", "/a/", "/e/", "/v/", "/s/"} {
		if strings.HasPrefix(parsed.Path, prefix) {
			parsed.Scheme, parsed.Host = "https", "erablaga.ru"
			return parsed.String()
		}
	}
	return ""
}

func classifyPush(status int, retryAfter string, now time.Time) pushResult {
	if status >= 200 && status < 300 {
		return pushResult{accepted: true}
	}
	result := pushResult{
		code:  fmt.Sprintf("http_%d", status),
		retry: status == http.StatusTooManyRequests || status == http.StatusRequestTimeout || status >= 500,
	}
	if result.retry {
		if seconds, err := strconv.ParseInt(retryAfter, 10, 32); err == nil && seconds >= 0 {
			result.retryAfter = time.Duration(seconds) * time.Second
		} else if expires, err := http.ParseTime(retryAfter); err == nil && expires.After(now) {
			result.retryAfter = expires.Sub(now)
		}
	}
	return result
}

type apnsProvider struct {
	client     *http.Client
	team       string
	keyID      string
	topic      string
	privateKey *ecdsa.PrivateKey

	mu       sync.Mutex
	jwt      string
	signedAt time.Time
}

func parseAPNSKey(data []byte) (*ecdsa.PrivateKey, error) {
	block, _ := pem.Decode(data)
	if block == nil {
		return nil, errors.New("APNs private key must be PEM")
	}
	key, err := x509.ParsePKCS8PrivateKey(block.Bytes)
	if err != nil {
		return nil, errors.New("invalid APNs PKCS8 private key")
	}
	privateKey, ok := key.(*ecdsa.PrivateKey)
	if !ok || privateKey.Curve.Params().Name != "P-256" {
		return nil, errors.New("APNs private key must use P-256")
	}
	return privateKey, nil
}

func (provider *apnsProvider) signedToken(now time.Time) (string, error) {
	provider.mu.Lock()
	defer provider.mu.Unlock()
	if provider.jwt != "" && now.Sub(provider.signedAt) < 45*time.Minute {
		return provider.jwt, nil
	}
	header, _ := json.Marshal(map[string]string{"alg": "ES256", "kid": provider.keyID})
	claims, _ := json.Marshal(map[string]any{"iss": provider.team, "iat": now.Unix()})
	encoding := base64.RawURLEncoding
	content := encoding.EncodeToString(header) + "." + encoding.EncodeToString(claims)
	hash := sha256.Sum256([]byte(content))
	r, s, err := ecdsa.Sign(rand.Reader, provider.privateKey, hash[:])
	if err != nil {
		return "", err
	}
	signature := make([]byte, 64)
	r.FillBytes(signature[:32])
	s.FillBytes(signature[32:])
	provider.jwt = content + "." + encoding.EncodeToString(signature)
	provider.signedAt = now
	return provider.jwt, nil
}

func (provider *apnsProvider) send(ctx context.Context, push pushMessage) pushResult {
	now := time.Now()
	token, err := provider.signedToken(now)
	if err != nil {
		return pushResult{code: "apns_signing_failure"}
	}
	host := "https://api.push.apple.com"
	if push.environment == "sandbox" {
		host = "https://api.sandbox.push.apple.com"
	}
	campaignID := strconv.FormatInt(push.campaignID, 10)
	body, _ := json.Marshal(map[string]any{
		"aps": map[string]any{
			"alert": map[string]string{"title": push.title, "body": push.body},
		},
		"campaign_id": campaignID,
		"deep_link":   push.deepLink,
		"type":        push.eventType(),
		"category_id": push.category(),
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, host+"/3/device/"+url.PathEscape(push.token), bytes.NewReader(body))
	if err != nil {
		return pushResult{code: "apns_request_failure"}
	}
	req.Header.Set("authorization", "bearer "+token)
	req.Header.Set("content-type", "application/json")
	req.Header.Set("apns-topic", provider.topic)
	req.Header.Set("apns-push-type", "alert")
	req.Header.Set("apns-expiration", strconv.FormatInt(push.expiresAt.Unix(), 10))
	if !push.test {
		req.Header.Set("apns-collapse-id", "campaign:"+campaignID)
	}
	response, err := provider.client.Do(req)
	if err != nil {
		return pushResult{retry: true, code: "apns_transport_failure"}
	}
	defer response.Body.Close()
	var info struct {
		Reason string
	}
	if response.StatusCode >= 400 {
		_ = json.NewDecoder(http.MaxBytesReader(nil, response.Body, 4096)).Decode(&info)
	}
	switch {
	case response.StatusCode == http.StatusGone && info.Reason == "Unregistered":
		return pushResult{invalidToken: true, code: info.Reason}
	case response.StatusCode == http.StatusBadRequest &&
		(info.Reason == "BadDeviceToken" || info.Reason == "DeviceTokenNotForTopic"):
		return pushResult{code: info.Reason}
	}
	return classifyPush(response.StatusCode, response.Header.Get("Retry-After"), now)
}

type fcmProvider struct {
	client  *http.Client
	project string
	baseURL string
}

func (provider *fcmProvider) send(ctx context.Context, push pushMessage) pushResult {
	now := time.Now()
	campaignID := strconv.FormatInt(push.campaignID, 10)
	ttl := min(max(0, int64(push.expiresAt.Sub(now)/time.Second)), 2419200)
	android := map[string]any{"ttl": fmt.Sprintf("%ds", ttl)}
	if !push.test {
		android["notification"] = map[string]string{"tag": "campaign:" + campaignID}
	}
	body, _ := json.Marshal(map[string]any{
		"message": map[string]any{
			"token":        push.token,
			"notification": map[string]string{"title": push.title, "body": push.body},
			"data": map[string]string{
				"campaign_id": campaignID, "deep_link": push.deepLink,
				"type": push.eventType(), "category_id": push.category(),
			},
			"android": android,
		},
	})
	endpoint := provider.baseURL + "/v1/projects/" + url.PathEscape(provider.project) + "/messages:send"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return pushResult{code: "fcm_request_failure"}
	}
	req.Header.Set("content-type", "application/json")
	response, err := provider.client.Do(req)
	if err != nil {
		return pushResult{retry: true, code: "fcm_transport_failure"}
	}
	defer response.Body.Close()
	var info struct {
		Error struct {
			Details []struct {
				ErrorCode       string `json:"errorCode"`
				Type            string `json:"@type"`
				FieldViolations []struct {
					Field string `json:"field"`
				} `json:"fieldViolations"`
			}
		}
	}
	if response.StatusCode >= 400 {
		_ = json.NewDecoder(http.MaxBytesReader(nil, response.Body, 4096)).Decode(&info)
	}
	for _, detail := range info.Error.Details {
		switch {
		case response.StatusCode == http.StatusNotFound && detail.ErrorCode == "UNREGISTERED":
			return pushResult{invalidToken: true, code: detail.ErrorCode}
		case response.StatusCode == http.StatusForbidden && detail.ErrorCode == "SENDER_ID_MISMATCH":
			return pushResult{code: detail.ErrorCode}
		case response.StatusCode == http.StatusBadRequest && detail.Type == "type.googleapis.com/google.rpc.BadRequest":
			for _, violation := range detail.FieldViolations {
				if violation.Field == "message.token" {
					return pushResult{invalidToken: true, code: "invalid_fcm_token"}
				}
			}
		}
	}
	result := classifyPush(response.StatusCode, response.Header.Get("Retry-After"), now)
	if response.StatusCode == http.StatusTooManyRequests {
		result.retryAfter = max(time.Minute, result.retryAfter)
	}
	return result
}
