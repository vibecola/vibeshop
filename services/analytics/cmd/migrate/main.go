// Команда analytics-migrate — применяет SQL-миграции БД analytics и завершается.
//
// Запускается one-shot контейнером перед воркером (exit 0 = успех). Файлы
// миграций встроены в бинарник (go:embed), так что образ и схема разъехаться не
// могут: применяется ровно то, что собрано.
package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"syscall"

	"github.com/buildshop/analytics"
	"github.com/buildshop/analytics/internal/config"
	"github.com/buildshop/analytics/internal/migrate"
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))
	log = log.With("service", "analytics-migrate")

	cfg, err := config.Load()
	if err != nil {
		log.Error("некорректная конфигурация", "error", err)
		os.Exit(1)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	if err := migrate.Run(ctx, cfg.DSN(), analytics.Migrations, "migrations", log); err != nil {
		// Ненулевой код обязателен: docker-compose держит воркер на
		// service_completed_successfully, и сломанная миграция должна оставить
		// работать прежний контейнер, а не запустить новый на полусхеме.
		log.Error("миграции не применены", "error", err)
		os.Exit(1)
	}
}
