// Package migrate — раннер SQL-миграций БД analytics.
//
// Применяет нумерованные файлы из встроенной FS в порядке имён; каждая миграция
// в отдельной транзакции. Forward-only: down-миграций нет, откат делается
// откатом Docker-образа.
//
// Защита от параллельного запуска — pg_advisory_lock: миграции применяет
// one-shot контейнер, а реплик у него может оказаться больше одной.
package migrate

import (
	"context"
	"fmt"
	"io/fs"
	"log/slog"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// advisoryLockID — свой, отдельный от api-server: блокировки в одном кластере
// живут в общем пространстве, и совпадение заставило бы две несвязанные миграции
// ждать друг друга.
const advisoryLockID = 7654321201

const createMigrationsTable = `
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT        PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE schema_migrations IS
    'Учёт применённых миграций. Управляется cmd/migrate — не редактировать вручную.';`

// connectAttempts/connectDelay — postgres может быть ещё не готов: контейнер
// миграций поднимается сразу за ним.
const (
	connectAttempts = 10
	connectDelay    = 3 * time.Second
)

// Run применяет все непримененные миграции. dir — папка внутри fsys.
func Run(ctx context.Context, dsn string, fsys fs.FS, dir string, log *slog.Logger) error {
	files, err := discover(fsys, dir)
	if err != nil {
		return err
	}
	log.Info("обнаружены файлы миграций", "count", len(files))

	conn, err := connect(ctx, dsn, log)
	if err != nil {
		return err
	}
	defer func() { _ = conn.Close(ctx) }()

	log.Info("ожидание advisory lock", "id", advisoryLockID)
	if _, err := conn.Exec(ctx, "SELECT pg_advisory_lock($1)", int64(advisoryLockID)); err != nil {
		return fmt.Errorf("не удалось взять advisory lock: %w", err)
	}
	defer func() {
		if _, err := conn.Exec(ctx, "SELECT pg_advisory_unlock($1)", int64(advisoryLockID)); err != nil {
			log.Error("не удалось отпустить advisory lock", "error", err)
			return
		}
		log.Info("advisory lock освобождён")
	}()
	log.Info("advisory lock получен")

	if _, err := conn.Exec(ctx, createMigrationsTable); err != nil {
		return fmt.Errorf("не удалось создать schema_migrations: %w", err)
	}

	applied, err := appliedVersions(ctx, conn)
	if err != nil {
		return err
	}
	log.Info("уже применено миграций", "count", len(applied))

	pending := make([]string, 0, len(files))
	for _, name := range files {
		if !applied[name] {
			pending = append(pending, name)
		}
	}
	if len(pending) == 0 {
		log.Info("новых миграций нет, база актуальна")
		return nil
	}

	for _, name := range pending {
		log.Info("применяю миграцию", "version", name)
		if err := apply(ctx, conn, fsys, dir, name); err != nil {
			return fmt.Errorf("миграция %s: %w", name, err)
		}
		log.Info("миграция применена", "version", name)
	}
	log.Info("все миграции успешно применены", "count", len(pending))
	return nil
}

func discover(fsys fs.FS, dir string) ([]string, error) {
	entries, err := fs.ReadDir(fsys, dir)
	if err != nil {
		return nil, fmt.Errorf("папка миграций не найдена (%s): %w", dir, err)
	}
	var files []string
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".sql") {
			files = append(files, e.Name())
		}
	}
	// Порядок имён — он же порядок применения: нумерованный префикс на это и
	// рассчитан. ReadDir и так отдаёт отсортированное, сортируем явно, чтобы это
	// было свойством кода, а не деталью реализации FS.
	sort.Strings(files)
	if len(files) == 0 {
		return nil, fmt.Errorf("в %s нет файлов .sql", dir)
	}
	return files, nil
}

func connect(ctx context.Context, dsn string, log *slog.Logger) (*pgx.Conn, error) {
	var lastErr error
	for attempt := 1; attempt <= connectAttempts; attempt++ {
		conn, err := pgx.Connect(ctx, dsn)
		if err == nil {
			return conn, nil
		}
		lastErr = err
		log.Warn("подключение к PostgreSQL не удалось",
			"attempt", attempt, "of", connectAttempts, "error", err)
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(connectDelay):
		}
	}
	return nil, fmt.Errorf("не удалось подключиться к PostgreSQL за %d попыток: %w",
		connectAttempts, lastErr)
}

func appliedVersions(ctx context.Context, conn *pgx.Conn) (map[string]bool, error) {
	rows, err := conn.Query(ctx, "SELECT version FROM schema_migrations")
	if err != nil {
		return nil, fmt.Errorf("не удалось прочитать schema_migrations: %w", err)
	}
	defer rows.Close()

	applied := make(map[string]bool)
	for rows.Next() {
		var version string
		if err := rows.Scan(&version); err != nil {
			return nil, err
		}
		applied[version] = true
	}
	return applied, rows.Err()
}

// apply — миграция и отметка о ней в одной транзакции: применённая, но не
// отмеченная миграция при следующем запуске поехала бы вторым разом.
func apply(ctx context.Context, conn *pgx.Conn, fsys fs.FS, dir, name string) error {
	sqlBytes, err := fs.ReadFile(fsys, dir+"/"+name)
	if err != nil {
		return err
	}

	tx, err := conn.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, stripOuterTransaction(string(sqlBytes))); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx,
		"INSERT INTO schema_migrations (version) VALUES ($1)", name); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// stripOuterTransaction убирает обрамляющие BEGIN;/COMMIT; из текста миграции.
//
// Часть файлов оборачивает себя в транзакцию сама (003 и далее), часть нет
// (001, 002). Оставленный внутри COMMIT закоммитил бы НАШУ транзакцию, и
// отметка в schema_migrations уехала бы отдельной, уже незащищённой операцией:
// упади она — и миграция при следующем запуске поехала бы вторым разом. Убрав
// обрамление, мы получаем ровно одну транзакцию на файл, включая отметку.
//
// Осторожно и обратимо: снимаем только если нашлось ровно по одному
// самостоятельному BEGIN; и COMMIT; и BEGIN идёт первым. Всё остальное
// (например, COMMIT посреди файла) оставляем как есть — такой файл знает про
// транзакции больше нас.
func stripOuterTransaction(sql string) string {
	lines := strings.Split(sql, "\n")

	begins, commits := 0, 0
	beginAt, commitAt := -1, -1
	for i, line := range lines {
		switch strings.ToUpper(strings.TrimSpace(line)) {
		case "BEGIN;":
			begins++
			beginAt = i
		case "COMMIT;":
			commits++
			commitAt = i
		}
	}
	if begins != 1 || commits != 1 || beginAt > commitAt {
		return sql
	}

	// Пустая строка вместо удаления: номера строк в тексте не сдвигаются, и
	// позиция из сообщения PostgreSQL по-прежнему указывает на нужную строку файла.
	lines[beginAt] = ""
	lines[commitAt] = ""
	return strings.Join(lines, "\n")
}
