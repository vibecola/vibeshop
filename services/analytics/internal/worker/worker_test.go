package worker

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"testing"

	"github.com/buildshop/analytics/internal/activity"
	"github.com/buildshop/analytics/internal/clicks"
	"github.com/buildshop/analytics/internal/events"
	"github.com/buildshop/analytics/internal/installs"
	"github.com/buildshop/analytics/internal/queue"
)

const deviceID = "11111111-1111-1111-1111-111111111111"

func quietLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func TestEntityTypeFromStreamKnown(t *testing.T) {
	for stream, want := range map[string]string{
		"analytics:product_view":    "product",
		"analytics:company_view":    "company",
		"analytics:specialist_view": "specialist",
		"analytics:project_view":    "project",
		"analytics:video_post_view": "video_post",
		"analytics:article_view":    "article",
	} {
		got, ok := EntityTypeFromStream(stream)
		if !ok || got != want {
			t.Fatalf("%s → %q/%v, ожидалось %q", stream, got, ok, want)
		}
	}
}

func TestEntityTypeFromStreamUnknownIsRejected(t *testing.T) {
	// Незнакомый тип или опечатка: записи будут заакнуты и пропущены, а не
	// записаны с мусорным entity_type.
	for _, stream := range []string{"analytics:prodcut_view", "analytics:random", "garbage"} {
		if _, ok := EntityTypeFromStream(stream); ok {
			t.Fatalf("%s должен быть отвергнут", stream)
		}
	}
}

func TestEntityTypeFromStreamPayloadStreams(t *testing.T) {
	// payload-стримы → "" (entity_type читается из payload, не из имени стрима).
	// analytics:impression здесь же: показ бывает у любой сущности, и пачка из
	// ленты смешанная — entity_type обязан приходить полем, иначе имя стрима
	// пришлось бы выбирать на каждый объект отдельно.
	for _, stream := range []string{
		"analytics:contacts_click", "analytics:favorite", "analytics:cart",
		"analytics:share", "analytics:impression",
	} {
		got, ok := EntityTypeFromStream(stream)
		if !ok || got != "" {
			t.Fatalf("%s → %q/%v, ожидалась пустая строка", stream, got, ok)
		}
	}
}

func TestParseBatchReadsActionAndSourceFromPayload(t *testing.T) {
	recs, broken := ParseBatch("", []queue.Message{
		{ID: "1-0", Fields: map[string]string{
			"entity_type": "product",
			"entity_id":   "101",
			"action":      "favorite_added",
			"source":      "catalog",
			"device_id":   deviceID,
		}},
	}, quietLogger())

	if len(recs) != 1 || len(broken) != 0 {
		t.Fatalf("recs=%d broken=%d", len(recs), len(broken))
	}
	ev := recs[0].event
	if ev.EntityType != "product" || ev.Action != "favorite_added" ||
		ev.Source == nil || *ev.Source != "catalog" {
		t.Fatalf("разобрано неверно: %+v", ev)
	}
	if recs[0].msgID != "1-0" {
		t.Fatalf("msg_id = %q", recs[0].msgID)
	}
}

func TestParseBatchSeparatesBroken(t *testing.T) {
	recs, broken := ParseBatch("product", []queue.Message{
		{ID: "1-0", Fields: map[string]string{"entity_id": "42", "device_id": deviceID, "ts": "1700000000000"}},
		{ID: "2-0", Fields: map[string]string{"entity_id": "not-a-number"}},
		{ID: "3-0", Fields: map[string]string{"device_id": deviceID}},
	}, quietLogger())

	if len(recs) != 1 || recs[0].event.EntityID != 42 {
		t.Fatalf("ожидалось одно валидное событие, получено %d", len(recs))
	}
	// Битые ack-аются сразу — иначе мусор навсегда останется в pending и
	// заблокирует стрим. Валидное будет заакано только после записи.
	if len(broken) != 2 || broken[0] != "2-0" || broken[1] != "3-0" {
		t.Fatalf("broken = %v", broken)
	}
}

func TestParseBatchEmpty(t *testing.T) {
	recs, broken := ParseBatch("product", nil, quietLogger())
	if len(recs) != 0 || len(broken) != 0 {
		t.Fatalf("recs=%d broken=%d", len(recs), len(broken))
	}
}

// --------------------------------------------------------------------------- //
// Разбор упавшей пачки по одному
// --------------------------------------------------------------------------- //

// fakeStore валит события, попавшие в poison, и умеет притворяться мёртвой БД.
type fakeStore struct {
	poison  map[int64]bool
	pingErr error
	calls   int

	// installs — что пришло в HandleInstalls, и installErr — чем ответить.
	installs   []installs.Install
	installErr error

	// clicks — что пришло в HandleClicks, и clickErr — чем ответить.
	clicks   []clicks.Click
	clickErr error

	// activity — что пришло в HandleActivity, и activityErr — чем ответить.
	activity    []activity.Ping
	activityErr error
}

func (f *fakeStore) HandleBatch(_ context.Context, evs []events.Event) error {
	f.calls++
	for _, e := range evs {
		if f.poison[e.EntityID] {
			return errors.New("нельзя записать это событие")
		}
	}
	return nil
}

func (f *fakeStore) HandleInstalls(_ context.Context, items []installs.Install) error {
	if f.installErr != nil {
		return f.installErr
	}
	f.installs = append(f.installs, items...)
	return nil
}

func (f *fakeStore) HandleClicks(_ context.Context, items []clicks.Click) error {
	if f.clickErr != nil {
		return f.clickErr
	}
	f.clicks = append(f.clicks, items...)
	return nil
}

func (f *fakeStore) HandleActivity(_ context.Context, items []activity.Ping) error {
	if f.activityErr != nil {
		return f.activityErr
	}
	f.activity = append(f.activity, items...)
	return nil
}

func (f *fakeStore) Ping(context.Context) error { return f.pingErr }

func records(ids ...int64) []record {
	recs := make([]record, 0, len(ids))
	for _, id := range ids {
		recs = append(recs, record{
			msgID: string(rune('0'+id)) + "-0",
			event: events.Event{EntityType: "product", EntityID: id, Action: "view"},
		})
	}
	return recs
}

// БД жива, а событие она принимать отказывается — значит дело в самих данных, и
// повтор его не вылечит никогда. Такое выбрасывается, иначе оно навсегда
// заблокировало бы свой стрим.
func TestRetryOneByOneDropsPoisonWhenDBIsAlive(t *testing.T) {
	w := &Worker{store: &fakeStore{poison: map[int64]bool{2: true}}, log: quietLogger()}

	acked := w.retryOneByOne(context.Background(), records(1, 2, 3), quietLogger())

	if len(acked) != 3 {
		t.Fatalf("ожидался ack всех трёх (два записанных + отброшенное), получено %v", acked)
	}
}

// БД недоступна — не ack-аем ничего из неудавшегося: перечитаем как pending.
func TestRetryOneByOneKeepsPendingWhenDBIsDown(t *testing.T) {
	store := &fakeStore{
		poison:  map[int64]bool{1: true, 2: true, 3: true},
		pingErr: errors.New("connection refused"),
	}
	w := &Worker{store: store, log: quietLogger()}

	acked := w.retryOneByOne(context.Background(), records(1, 2, 3), quietLogger())

	if len(acked) != 0 {
		t.Fatalf("при мёртвой БД ack-ать нечего, получено %v", acked)
	}
}

// Частичный успех при мёртвой БД: записанное ack-аем, остальное оставляем.
func TestRetryOneByOneAcksOnlyWrittenWhenDBIsDown(t *testing.T) {
	store := &fakeStore{
		poison:  map[int64]bool{3: true},
		pingErr: errors.New("connection refused"),
	}
	w := &Worker{store: store, log: quietLogger()}

	acked := w.retryOneByOne(context.Background(), records(1, 2, 3), quietLogger())

	if len(acked) != 2 {
		t.Fatalf("ожидался ack двух записанных, получено %v", acked)
	}
}

// Стрим установок обязан разбираться отдельной веткой ДО EntityTypeFromStream:
// по конвенции имён "analytics:app_install" даёт entity_type "app_install",
// которого в AllowedEntityTypes нет, — то есть без ранней ветки постбэки молча
// ack-ались бы как «записи из неизвестного стрима».
func TestInstallStreamIsNotAnEntityStream(t *testing.T) {
	if _, ok := EntityTypeFromStream(InstallStream); ok {
		t.Fatal("стрим установок не должен разбираться как поток событий сущности")
	}
}

// Стрим переходов разбирается своей веткой, как и стрим установок: попади он в
// общий разбор — EntityTypeFromStream вывела бы из имени сущность «app_click»,
// которой нет, и пачка молча уехала бы в ack как «неизвестный стрим».
func TestClickStreamIsNotAnEntityStream(t *testing.T) {
	if _, ok := EntityTypeFromStream(ClickStream); ok {
		t.Fatal("стрим переходов не должен разбираться как поток событий сущности")
	}
}

// Стрим пингов присутствия — та же история: без своей ветки имя дало бы
// сущность «app_activity», которой нет.
func TestActivityStreamIsNotAnEntityStream(t *testing.T) {
	if _, ok := EntityTypeFromStream(ActivityStream); ok {
		t.Fatal("стрим присутствия не должен разбираться как поток событий сущности")
	}
}

// Битый пинг (без device_id) не ломает пачку: он логируется и ack-ается, а
// целый доезжает до хранилища вместе с аккаунтом.
func TestParseActivitySkipsBrokenAndKeepsAccount(t *testing.T) {
	items, ids := parseActivity([]queue.Message{
		{ID: "1-0", Fields: map[string]string{"device_id": "dev-1234567890", "ts": "1755000045123", "account_id": "7"}},
		{ID: "2-0", Fields: map[string]string{"ts": "1755000045123"}},
	}, quietLogger())
	if len(items) != 1 {
		t.Fatalf("ожидался один пинг, получено %d", len(items))
	}
	if items[0].AccountID == nil || *items[0].AccountID != 7 {
		t.Fatalf("аккаунт пинга потерян: %+v", items[0])
	}
	if len(ids) != 2 {
		t.Fatalf("битый пинг тоже обязан уйти в ack, получено %v", ids)
	}
}

// Отказ хранилища оставляет пачку в pending: ack не вызывается, и пачка
// перечитается целиком — повтор гасит ключ (устройство, минута).
func TestProcessActivityKeepsBatchPendingOnStoreError(t *testing.T) {
	store := &fakeStore{activityErr: errors.New("connection refused")}
	// consumer nil: дойди ветка до ack, тест упал бы с паникой — это и есть
	// проверка, что при отказе хранилища ack не зовётся.
	w := &Worker{store: store, log: quietLogger()}
	batch := queue.Batch{Stream: ActivityStream, Messages: []queue.Message{
		{ID: "1-0", Fields: map[string]string{"device_id": "dev-1234567890"}},
	}}
	w.processActivity(context.Background(), batch, quietLogger())
	if len(store.activity) != 0 {
		t.Fatalf("при отказе хранилища пингов быть не должно, получено %d", len(store.activity))
	}
}
