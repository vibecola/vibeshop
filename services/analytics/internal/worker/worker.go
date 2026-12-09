// Package worker — главный цикл потребителя аналитики.
//
// Читает стримы consumer-группой, разбирает записи в события, отдаёт их в store
// и ack-ает только то, что реально записано. Всё, что не заакано, остаётся в PEL
// и подбирается на следующем проходе (ReadPending) или другим консьюмером
// (XAUTOCLAIM).
package worker

import (
	"context"
	"errors"
	"log/slog"
	"strings"
	"time"

	"github.com/buildshop/analytics/internal/activity"
	"github.com/buildshop/analytics/internal/clicks"
	"github.com/buildshop/analytics/internal/config"
	"github.com/buildshop/analytics/internal/events"
	"github.com/buildshop/analytics/internal/installs"
	"github.com/buildshop/analytics/internal/queue"
)

// payloadEntityStreams — стримы, где entity_type (и action) приходят в payload,
// а не в имени стрима. Один стрим на семейство действий; конкретный action
// различается полем payload.
var payloadEntityStreams = map[string]bool{
	"analytics:contacts_click": true, // action=contacts_click
	"analytics:favorite":       true, // action=favorite_added | favorite_removed
	"analytics:cart":           true, // action=add_to_cart | remove_from_cart
	"analytics:share":          true, // action=share, entity_type — любой
	// action=impression. Стрим один на все entity_type, хотя показ бывает у
	// каждого: пачка показов смешанная по своей природе — в ленте рядом товар,
	// ролик и статья, — и разложив её по шести стримам, продюсер делал бы шесть
	// XADD вместо одного, а одна пачка размазывалась бы по шести группам.
	"analytics:impression": true,
	// action=article_read. Тоже payload-стрим, хотя entity_type у него всегда
	// article: суффикс "_view" в имени вывел бы разбор на «сущность article_read»,
	// а заводить ради одного случая второе правило вывода имени незачем.
	"analytics:article_read": true,
	// action=checkout_started | order_created. Одно семейство — воронка
	// оформления, — а entity_type у событий внутри разный (company и order):
	// у начатого оформления заказа ещё нет, привязывать его не к чему, кроме
	// компании, чья это корзина.
	"analytics:checkout": true,
}

// InstallStream — стрим постбэков AppMetrica об установках приложения.
//
// Разбирается отдельной веткой в processBatch, а не через events: это не
// событие взаимодействия с сущностью, и общего с ними у него ровно столько,
// сколько с любой другой очередью — транспорт.
const InstallStream = "analytics:app_install"

// ClickStream — стрим переходов по партнёрским ссылкам компаний.
//
// Продюсер здесь наш собственный: роут `/r/{ref}` frontend-next зовёт
// api-server, тот кладёт запись сюда и отвечает редиректом. Ветка отдельная от
// установок по той же причине, по какой у них отдельная таблица (миграция
// 025): у перехода нет ни устройства, ни атрибуции — он говорит о попытке, а
// не о результате.
const ClickStream = "analytics:app_click"

// ActivityStream — стрим пингов присутствия (миграция 028).
//
// Продюсер — api-server (services/app_activity.py): один пинг на устройство в
// минуту по заголовку X-Device-Id любого запроса приложения. Это не событие
// (нет сущности и действия), поэтому ветка своя, как у установок и переходов,
// а таблица — app_activity, не events.
const ActivityStream = "analytics:app_activity"

// Store — то, что воркеру нужно от хранилища. Интерфейс ради тестов: цикл
// проверяется без живого Postgres.
type Store interface {
	HandleBatch(ctx context.Context, evs []events.Event) error
	// HandleInstalls — установки приложения (миграция 022). Отдельным методом,
	// а не ещё одним видом события: у установки нет ни entity_type, ни action,
	// ни дневного агрегата, и приезжает она не от нашего приложения, а от
	// AppMetrica через api-server.
	HandleInstalls(ctx context.Context, items []installs.Install) error
	// HandleClicks — переходы по партнёрским ссылкам (миграция 025). Знаменатель
	// к установкам: сколько раз по ссылке компании перешли, чтобы столько-то
	// установок из этого получилось.
	HandleClicks(ctx context.Context, items []clicks.Click) error
	// HandleActivity — пинги присутствия (миграция 028): «устройство X было
	// живо в минуту Y». Сырьё аудиторного агрегата наравне с events.
	HandleActivity(ctx context.Context, items []activity.Ping) error
	Ping(ctx context.Context) error
}

type Worker struct {
	cfg      *config.Config
	consumer *queue.Consumer
	store    Store
	log      *slog.Logger
}

func New(cfg *config.Config, consumer *queue.Consumer, store Store, log *slog.Logger) *Worker {
	return &Worker{cfg: cfg, consumer: consumer, store: store, log: log}
}

// EntityTypeFromStream: "analytics:product_view" → "product";
// "analytics:favorite" → "" (entity_type читается из payload);
// незнакомый стрим → ok=false, записи пропускаются.
func EntityTypeFromStream(stream string) (string, bool) {
	if payloadEntityStreams[stream] {
		return "", true
	}
	name := stream
	if _, after, found := strings.Cut(stream, ":"); found {
		name = after
	}
	entityType := strings.TrimSuffix(name, "_view")
	if !events.AllowedEntityTypes[entityType] {
		return "", false
	}
	return entityType, true
}

// record — событие вместе с id сообщения, которым оно приехало: без этой связи
// нельзя заакать ровно то, что записалось.
type record struct {
	msgID string
	event events.Event
}

// ParseBatch разбирает записи стрима. Битые логируются и всё равно попадают в
// список на ack: мусор не должен вечно висеть в pending и блокировать группу.
func ParseBatch(entityType string, msgs []queue.Message, log *slog.Logger) (recs []record, brokenIDs []string) {
	for _, msg := range msgs {
		ev, err := events.FromFields(entityType, msg.Fields)
		if err != nil {
			log.Warn("пропуск битой записи",
				"message_id", msg.ID, "entity_type", entityType, "error", err)
			brokenIDs = append(brokenIDs, msg.ID)
			continue
		}
		recs = append(recs, record{msgID: msg.ID, event: ev})
	}
	return recs, brokenIDs
}

// Run крутит цикл до отмены контекста. once=true — обработать одну порцию и выйти.
func (w *Worker) Run(ctx context.Context, once bool) {
	// Свои незаакнутые сообщения — до всего остального: процесс мог упасть
	// между записью и XACK, а по ">" они больше никогда не придут.
	if batches, err := w.consumer.ReadPending(ctx, w.cfg.BatchSize); err != nil {
		w.log.Error("не удалось прочитать pending", "error", err)
	} else if len(batches) > 0 {
		w.log.Info("подобраны записи после рестарта", "batches", len(batches))
		w.processAll(ctx, batches)
	}

	lastClaim := time.Now()
	for ctx.Err() == nil {
		if time.Since(lastClaim) >= w.cfg.ClaimEvery {
			lastClaim = time.Now()
			batches, err := w.consumer.Claim(ctx, w.cfg.BatchSize, w.cfg.ClaimMinIdle)
			if err != nil && ctx.Err() == nil {
				w.log.Error("XAUTOCLAIM не удался", "error", err)
			}
			if len(batches) > 0 {
				w.log.Info("подобраны брошенные записи", "batches", len(batches))
				w.processAll(ctx, batches)
			}
		}

		batches, err := w.consumer.ReadNew(ctx, w.cfg.BatchSize, w.cfg.Block)
		if err != nil {
			if ctx.Err() != nil || errors.Is(err, context.Canceled) {
				return
			}
			// Redis мог уехать в рестарт — не крутим цикл вхолостую.
			w.log.Error("чтение стримов не удалось", "error", err)
			select {
			case <-ctx.Done():
				return
			case <-time.After(5 * time.Second):
			}
			continue
		}

		if len(batches) == 0 {
			if once {
				w.log.Info("--once: данных нет, выходим")
				return
			}
			continue
		}

		w.processAll(ctx, batches)
		if once {
			return
		}
	}
}

func (w *Worker) processAll(ctx context.Context, batches []queue.Batch) {
	for _, batch := range batches {
		w.processBatch(ctx, batch)
	}
}

func (w *Worker) processBatch(ctx context.Context, batch queue.Batch) {
	log := w.log.With("stream", batch.Stream)

	if batch.Stream == InstallStream {
		w.processInstalls(ctx, batch, log)
		return
	}
	if batch.Stream == ClickStream {
		w.processClicks(ctx, batch, log)
		return
	}
	if batch.Stream == ActivityStream {
		w.processActivity(ctx, batch, log)
		return
	}

	entityType, ok := EntityTypeFromStream(batch.Stream)
	if !ok {
		// Незнакомый стрим: ack-аем, чтобы не зациклиться, и логируем.
		ids := make([]string, 0, len(batch.Messages))
		for _, m := range batch.Messages {
			ids = append(ids, m.ID)
		}
		w.ack(ctx, batch.Stream, ids, log)
		log.Warn("пропуск записей из неизвестного стрима", "count", len(ids))
		return
	}

	recs, ackIDs := ParseBatch(entityType, batch.Messages, log)
	if len(recs) > 0 {
		evs := make([]events.Event, len(recs))
		for i, r := range recs {
			evs[i] = r.event
		}
		if err := w.store.HandleBatch(ctx, evs); err != nil {
			log.Error("запись пачки не удалась, разбираю по одному", "count", len(evs), "error", err)
			ackIDs = append(ackIDs, w.retryOneByOne(ctx, recs, log)...)
		} else {
			for _, r := range recs {
				ackIDs = append(ackIDs, r.msgID)
			}
		}
	}

	w.ack(ctx, batch.Stream, ackIDs, log)
	if len(ackIDs) > 0 {
		log.Info("обработаны записи", "count", len(ackIDs))
	}
}

// retryOneByOne — разбор пачки, упавшей целиком, по одному событию.
//
// Причина у падения бывает двух видов, и различить их заранее нельзя: недоступный
// Postgres (тогда терять нельзя ничего) или одно отравленное событие, которое
// PostgreSQL отказывается принимать в принципе — например, экранированный нулевой байт
// в attributes, который jsonb хранить не умеет (а JSON-разбор его пропускает). Первое лечится повтором, второе повтором не лечится
// никогда, и, оставленное в pending, оно навсегда заблокировало бы свой стрим.
//
// Поэтому: пишем по одному, а потом смотрим на живость пула. Пул отвечает —
// значит выжившие отказы это данные, и их надо выбросить громким ERROR'ом. Пул
// не отвечает — ack-аем только то, что успело записаться, остальное перечитаем.
func (w *Worker) retryOneByOne(ctx context.Context, recs []record, log *slog.Logger) []string {
	var ok, failed []string
	for _, r := range recs {
		if err := w.store.HandleBatch(ctx, []events.Event{r.event}); err != nil {
			log.Error("событие не записалось",
				"message_id", r.msgID,
				"entity_type", r.event.EntityType,
				"entity_id", r.event.EntityID,
				"action", r.event.Action,
				"error", err)
			failed = append(failed, r.msgID)
			continue
		}
		ok = append(ok, r.msgID)
	}

	if len(failed) == 0 {
		return ok
	}

	pingCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if err := w.store.Ping(pingCtx); err != nil {
		log.Error("БД недоступна — незаписанное останется в pending",
			"pending", len(failed), "error", err)
		return ok
	}

	log.Error("события отброшены: БД жива, но принимать их отказывается",
		"dropped", len(failed))
	return append(ok, failed...)
}

// processInstalls — ветка стрима установок.
//
// Разбор по одному не делается в отличие от событий: пачка маленькая (постбэки
// приходят поштучно), а «отравленной» строки у неё быть почти не может — весь
// разбор это обрезка строк. Упавшая запись остаётся в pending и перечитается.
func (w *Worker) processInstalls(ctx context.Context, batch queue.Batch, log *slog.Logger) {
	var (
		items []installs.Install
		ids   []string
	)
	for _, msg := range batch.Messages {
		item, err := installs.FromFields(msg.Fields)
		if err != nil {
			log.Warn("пропуск битой установки", "message_id", msg.ID, "error", err)
			// Битую всё равно ack-аем: мусор не должен вечно висеть в pending.
			ids = append(ids, msg.ID)
			continue
		}
		if !item.HasCompany() {
			// Строку пишем (факт установки дороже её источника), но молчать об
			// этом нельзя: это значит, что ссылка партнёра собрана неверно.
			log.Warn("установка без company_id", "message_id", msg.ID,
				"device_id", item.DeviceID)
		}
		items = append(items, item)
		ids = append(ids, msg.ID)
	}

	if len(items) > 0 {
		if err := w.store.HandleInstalls(ctx, items); err != nil {
			log.Error("запись установок не удалась", "count", len(items), "error", err)
			// Ничего не ack-аем, включая битые: они приехали одной пачкой и
			// будут перечитаны вместе с ней.
			return
		}
	}

	w.ack(ctx, batch.Stream, ids, log)
	if len(ids) > 0 {
		log.Info("обработаны установки", "count", len(ids))
	}
}

// processClicks — ветка стрима переходов по партнёрским ссылкам.
//
// Разбор по одному не делается по той же причине, что у установок: весь разбор
// это обрезка строк, отравить им БД нечем, а упавшая пачка останется в pending
// и перечитается.
//
// Переход без компании НЕ логируется предупреждением, в отличие от установки.
// У установки безымянность означает сломанный шаблон постбэка — редкое ЧП. У
// перехода она штатна: по ссылке удалённой компании продолжают ходить, а
// неизвестный токен для нас неотличим от чужой ссылки, набранной руками, и
// такого шума в логе было бы ровно столько, сколько ботов ходит по ссылкам.
func (w *Worker) processClicks(ctx context.Context, batch queue.Batch, log *slog.Logger) {
	var (
		items []clicks.Click
		ids   []string
	)
	for _, msg := range batch.Messages {
		item, err := clicks.FromFields(msg.Fields)
		if err != nil {
			log.Warn("пропуск битого перехода", "message_id", msg.ID, "error", err)
			ids = append(ids, msg.ID)
			continue
		}
		items = append(items, item)
		ids = append(ids, msg.ID)
	}

	if len(items) > 0 {
		if err := w.store.HandleClicks(ctx, items); err != nil {
			log.Error("запись переходов не удалась", "count", len(items), "error", err)
			// Ничего не ack-аем: пачка перечитается целиком, а повтор погасит
			// click_uid (миграция 025).
			return
		}
	}

	w.ack(ctx, batch.Stream, ids, log)
	if len(ids) > 0 {
		log.Info("обработаны переходы", "count", len(ids))
	}
}

// processActivity — ветка стрима пингов присутствия.
//
// Разбор как у переходов: весь разбор это обрезка строк, отравить БД нечем,
// а упавшая пачка остаётся в pending и перечитается — повтор гасит первичный
// ключ (устройство, минута).
func (w *Worker) processActivity(ctx context.Context, batch queue.Batch, log *slog.Logger) {
	items, ids := parseActivity(batch.Messages, log)

	if len(items) > 0 {
		if err := w.store.HandleActivity(ctx, items); err != nil {
			log.Error("запись пингов присутствия не удалась", "count", len(items), "error", err)
			return
		}
	}

	w.ack(ctx, batch.Stream, ids, log)
	if len(ids) > 0 {
		log.Info("обработаны пинги присутствия", "count", len(ids))
	}
}

// parseActivity разбирает пачку пингов; битые логируются и всё равно идут в
// ack — мусор не должен вечно висеть в pending.
func parseActivity(msgs []queue.Message, log *slog.Logger) (items []activity.Ping, ids []string) {
	for _, msg := range msgs {
		item, err := activity.FromFields(msg.Fields)
		if err != nil {
			log.Warn("пропуск битого пинга присутствия", "message_id", msg.ID, "error", err)
			ids = append(ids, msg.ID)
			continue
		}
		items = append(items, item)
		ids = append(ids, msg.ID)
	}
	return items, ids
}

func (w *Worker) ack(ctx context.Context, stream string, ids []string, log *slog.Logger) {
	if len(ids) == 0 {
		return
	}
	if err := w.consumer.Ack(ctx, stream, ids); err != nil {
		// Записи уже в Postgres. Неудавшийся XACK означает лишь повторную
		// доставку, а от неё защищает event_id (у видео) — потерь нет.
		log.Error("XACK не удался", "count", len(ids), "error", err)
	}
}
