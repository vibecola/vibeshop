// Package api — внутренний HTTP-сервер сервиса аналитики.
//
// Существует ради одного: отдать наружу дневные агрегаты, не отдавая доступ к
// своей БД. Читателя сегодня ровно один — api-server, который строит из этих
// чисел кабинет компании.
//
// Направление вызова обратно тому, что уже есть у транскодера (тот стучится в
// /internal api-server'а), но контракт тот же: путь под /internal, заголовок
// X-Admin-Token, только внутренняя сеть Docker, наружу порт не публикуется.
//
// **Прав этот API не проверяет.** Кому принадлежит товар, знает mydb, которой
// здесь нет; любой запрос обслуживается для любого entity_id. Отсюда два
// следствия, которые нельзя терять из виду: список id обязан собирать
// вызывающий (он же владелец проверки), а сам токен по силе равен доступу ко
// всей аналитике целиком.
//
// Сервер стоит рядом с воркером в том же процессе, а не отдельным бинарником:
// пул к БД, конфиг и логгер у них общие, а работы у него столько, что отдельный
// контейнер стоил бы дороже, чем весит.
package api

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/buildshop/analytics/internal/observe"
	"github.com/buildshop/analytics/internal/reports"
)

// Таймауты чтения/записи — от зависшего клиента, а не про длительность
// запроса: отчёт по агрегатам быстрый, а соединение, которое никто не закрыл,
// держит горутину сколько угодно.
const (
	readTimeout     = 10 * time.Second
	writeTimeout    = 30 * time.Second
	idleTimeout     = 60 * time.Second
	shutdownTimeout = 5 * time.Second
	// Тело — это список entity_id; ограничение отсекает случайную заливку
	// гигабайта в ручку, которая ждёт список чисел.
	maxBodyBytes = 1 << 20
)

type Server struct {
	pool  *pgxpool.Pool
	token string
	log   *slog.Logger
}

// Serve поднимает HTTP-сервер и блокируется до отмены контекста.
func Serve(ctx context.Context, addr string, pool *pgxpool.Pool, token string, log *slog.Logger) error {
	if token == "" {
		return errors.New("ADMIN_TOKEN пуст — внутренний API не может быть открыт без него")
	}
	s := &Server{pool: pool, token: token, log: log}

	mux := http.NewServeMux()
	// Без токена: проверка живости не должна требовать секрета, а знания о том,
	// что сервис жив, никому не хватит.
	mux.HandleFunc("GET /internal/health", func(w http.ResponseWriter, r *http.Request) {
		if err := pool.Ping(r.Context()); err != nil {
			http.Error(w, "БД недоступна", http.StatusServiceUnavailable)
			return
		}
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})
	mux.Handle("POST /internal/reports/summary", s.auth(http.HandlerFunc(s.summary)))
	mux.Handle("POST /internal/reports/timeline", s.auth(http.HandlerFunc(s.timeline)))
	mux.Handle("POST /internal/reports/top", s.auth(http.HandlerFunc(s.top)))
	mux.Handle("POST /internal/reports/breakdown", s.auth(http.HandlerFunc(s.breakdown)))
	// Установки приложения (миграция 022). Отдельное тело: у отчёта нет ни
	// entity_type, ни списка entity_id — фильтр здесь по компаниям, и пустой
	// список означает «все», а не ошибку, потому что читает его админ.
	mux.Handle("POST /internal/reports/installs", s.auth(http.HandlerFunc(s.installs)))
	// Живой поток сырых событий — отладочная ручка, единственная во всём API,
	// которая читает events, а не агрегаты (почему так — в заголовке
	// internal/reports/live.go). Фильтра по entity_ids у неё нет вовсе: она
	// отвечает про весь поток сразу, поэтому звать её может только админская
	// ручка api-server, никогда кабинет компании.
	mux.Handle("POST /internal/reports/live", s.auth(http.HandlerFunc(s.live)))
	// Аудитория приложения (миграция 026). Ручек две, и разделены они по
	// ИСТОЧНИКУ, а не для удобства: `now` читает сырьё за окно в минуты (третье
	// и последнее исключение из правила «отчёты читают агрегаты»), `history` —
	// почасовой и дневной агрегат, куда можно спрашивать квартал. Одна ручка с
	// параметром `mode` рано или поздно получила бы «покажи за квартал» по
	// сырью. Фильтра по entity_ids у обеих нет — как и у живого потока, звать
	// их может только админская ручка api-server.
	mux.Handle("POST /internal/reports/online/now", s.auth(http.HandlerFunc(s.onlineNow)))
	mux.Handle("POST /internal/reports/online/history", s.auth(http.HandlerFunc(s.onlineHistory)))

	srv := &http.Server{
		Addr: addr,
		// Транзакция на запрос с продолжением трассы api-server (NEC-589).
		Handler:      observe.HTTP(mux),
		ReadTimeout:  readTimeout,
		WriteTimeout: writeTimeout,
		IdleTimeout:  idleTimeout,
	}

	errCh := make(chan error, 1)
	go func() {
		log.Info("внутренний API слушает", "addr", addr)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errCh <- err
		}
		close(errCh)
	}()

	select {
	case err := <-errCh:
		return err
	case <-ctx.Done():
		stopCtx, cancel := context.WithTimeout(context.Background(), shutdownTimeout)
		defer cancel()
		return srv.Shutdown(stopCtx)
	}
}

// auth — сверка X-Admin-Token.
//
// subtle.ConstantTimeCompare, а не ==: сравнение с ранним выходом на длинном
// секрете утекает его побайтово тому, кто умеет мерить время ответа.
func (s *Server) auth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get("X-Admin-Token")
		if subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			http.Error(w, "неверный токен", http.StatusUnauthorized)
			return
		}
		next.ServeHTTP(w, r)
	})
}

// queryBody — общая часть тела всех трёх ручек.
type queryBody struct {
	DateFrom   string  `json:"date_from"`
	DateTo     string  `json:"date_to"`
	EntityType string  `json:"entity_type"`
	EntityIDs  []int64 `json:"entity_ids"`
	// UniqueAction — по какому действию считать охват. Пусто — не считать.
	UniqueAction string `json:"unique_action"`
}

func (b queryBody) toQuery() (reports.Query, error) {
	from, err := time.Parse("2006-01-02", b.DateFrom)
	if err != nil {
		return reports.Query{}, fmt.Errorf("date_from: ожидался YYYY-MM-DD")
	}
	to, err := time.Parse("2006-01-02", b.DateTo)
	if err != nil {
		return reports.Query{}, fmt.Errorf("date_to: ожидался YYYY-MM-DD")
	}
	return reports.Query{
		DateFrom:   from,
		DateTo:     to,
		EntityType: b.EntityType,
		EntityIDs:  b.EntityIDs,
	}, nil
}

type topBody struct {
	queryBody
	Sort                string `json:"sort"`
	Limit               int    `json:"limit"`
	MinCardImpressions  int64  `json:"min_card_impressions"`
	MinViews            int64  `json:"min_views"`
	MinVideoImpressions int64  `json:"min_video_impressions"`
}

// breakdownBody — разрез по одному измерению.
//
// Action пустой означает «все действия»: у города это ровно то, что нужно
// («откуда приходят вообще»), а у способа связи наоборот — там разрез по
// действию и есть ответ («раскрыли номер, но не позвонили»).
type breakdownBody struct {
	queryBody
	Dimension string `json:"dimension"`
	Action    string `json:"action"`
}

// installsBody — период и фильтры отчёта об установках.
type installsBody struct {
	DateFrom   string  `json:"date_from"`
	DateTo     string  `json:"date_to"`
	CompanyIDs []int64 `json:"company_ids"`
	WithRows   bool    `json:"with_rows"`
	Limit      int     `json:"limit"`
	Offset     int     `json:"offset"`
}

func (s *Server) installs(w http.ResponseWriter, r *http.Request) {
	var body installsBody
	if !decode(w, r, &body) {
		return
	}
	from, err := time.Parse("2006-01-02", body.DateFrom)
	if err != nil {
		s.fail(w, http.StatusBadRequest, fmt.Errorf("date_from: ожидался YYYY-MM-DD"))
		return
	}
	to, err := time.Parse("2006-01-02", body.DateTo)
	if err != nil {
		s.fail(w, http.StatusBadRequest, fmt.Errorf("date_to: ожидался YYYY-MM-DD"))
		return
	}
	out, err := reports.GetInstalls(r.Context(), s.pool, reports.InstallsQuery{
		DateFrom:   from,
		DateTo:     to,
		CompanyIDs: body.CompanyIDs,
		WithRows:   body.WithRows,
		Limit:      body.Limit,
		Offset:     body.Offset,
	})
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	s.ok(w, out)
}

// liveBody — окно живого отчёта и курсор ленты.
//
// Своё тело, не queryBody: у отчёта нет ни периода в датах, ни списка
// entity_id — окно задаётся секундами назад от now(), а объекты не
// фильтруются вовсе.
type liveBody struct {
	WindowSeconds int    `json:"window_seconds"`
	EntityType    string `json:"entity_type"`
	Action        string `json:"action"`
	AfterID       int64  `json:"after_id"`
	Recent        int    `json:"recent"`
}

func (s *Server) live(w http.ResponseWriter, r *http.Request) {
	var body liveBody
	if !decode(w, r, &body) {
		return
	}
	if body.WindowSeconds < 0 {
		s.fail(w, http.StatusBadRequest, fmt.Errorf("window_seconds не может быть отрицательным"))
		return
	}
	out, err := reports.GetLive(r.Context(), s.pool, reports.LiveQuery{
		Window:     time.Duration(body.WindowSeconds) * time.Second,
		EntityType: body.EntityType,
		Action:     body.Action,
		AfterID:    body.AfterID,
		Recent:     body.Recent,
	})
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	s.ok(w, out)
}

// onlineNowBody — окно отчёта «кто в приложении сейчас».
//
// Своё тело, как у живого потока: ни периода в датах, ни списка entity_id —
// окно задаётся секундами назад от now().
type onlineNowBody struct {
	WindowSeconds int `json:"window_seconds"`
	Top           int `json:"top"`
}

func (s *Server) onlineNow(w http.ResponseWriter, r *http.Request) {
	var body onlineNowBody
	if !decode(w, r, &body) {
		return
	}
	if body.WindowSeconds < 0 {
		s.fail(w, http.StatusBadRequest, fmt.Errorf("window_seconds не может быть отрицательным"))
		return
	}
	out, err := reports.GetOnlineNow(r.Context(), s.pool, reports.OnlineNowQuery{
		Window: time.Duration(body.WindowSeconds) * time.Second,
		Top:    body.Top,
	})
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	s.ok(w, out)
}

// onlineHistoryBody — период истории аудитории.
//
// WithHours отдельным флагом: часы это 24 строки на сутки, и графику по дням за
// квартал они не нужны — а тепловой карте нужны только за неделю-другую.
type onlineHistoryBody struct {
	DateFrom  string `json:"date_from"`
	DateTo    string `json:"date_to"`
	WithHours bool   `json:"with_hours"`
}

func (s *Server) onlineHistory(w http.ResponseWriter, r *http.Request) {
	var body onlineHistoryBody
	if !decode(w, r, &body) {
		return
	}
	out, err := reports.GetOnlineHistory(r.Context(), s.pool, reports.OnlineHistoryQuery{
		DateFrom:  body.DateFrom,
		DateTo:    body.DateTo,
		WithHours: body.WithHours,
	})
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	s.ok(w, out)
}

func (s *Server) summary(w http.ResponseWriter, r *http.Request) {
	var body queryBody
	if !decode(w, r, &body) {
		return
	}
	q, err := body.toQuery()
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	out, err := reports.GetSummary(r.Context(), s.pool, q, body.UniqueAction)
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	s.ok(w, out)
}

func (s *Server) timeline(w http.ResponseWriter, r *http.Request) {
	var body queryBody
	if !decode(w, r, &body) {
		return
	}
	q, err := body.toQuery()
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	days, err := reports.GetTimeline(r.Context(), s.pool, q)
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	if days == nil {
		days = []reports.Day{}
	}
	s.ok(w, map[string]any{"days": days})
}

func (s *Server) top(w http.ResponseWriter, r *http.Request) {
	var body topBody
	if !decode(w, r, &body) {
		return
	}
	q, err := body.toQuery()
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	items, err := reports.GetTop(r.Context(), s.pool, reports.TopQuery{
		Query:               q,
		Sort:                reports.TopSort(body.Sort),
		Limit:               body.Limit,
		MinCardImpressions:  body.MinCardImpressions,
		MinViews:            body.MinViews,
		MinVideoImpressions: body.MinVideoImpressions,
	})
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	if items == nil {
		items = []reports.Item{}
	}
	s.ok(w, map[string]any{"items": items})
}

func (s *Server) breakdown(w http.ResponseWriter, r *http.Request) {
	var body breakdownBody
	if !decode(w, r, &body) {
		return
	}
	q, err := body.toQuery()
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	rows, err := reports.GetBreakdown(r.Context(), s.pool, q, body.Dimension, body.Action)
	if err != nil {
		s.fail(w, http.StatusBadRequest, err)
		return
	}
	if rows == nil {
		rows = []reports.BreakdownRow{}
	}
	s.ok(w, map[string]any{"rows": rows})
}

func decode(w http.ResponseWriter, r *http.Request, dst any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		http.Error(w, "некорректное тело запроса: "+err.Error(), http.StatusBadRequest)
		return false
	}
	return true
}

func (s *Server) ok(w http.ResponseWriter, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	if err := json.NewEncoder(w).Encode(payload); err != nil {
		s.log.Error("не удалось записать ответ", "error", err)
	}
}

// fail — 400 на всё, что отвергла валидация отчёта.
//
// Ошибки reports почти все про содержимое запроса (пустой список, неизвестная
// сортировка, кривой период); сбой БД среди них тоже возможен, и различать их
// по тексту было бы хрупко. Читатель здесь один и внутренний — ему важнее текст
// в логе, чем код ответа.
func (s *Server) fail(w http.ResponseWriter, code int, err error) {
	s.log.Warn("отчёт не построен", "error", err)
	http.Error(w, err.Error(), code)
}
