package config

import (
	"strings"
	"testing"
	"time"
)

// Проверяется Validate, а не Load: тот читает окружение и .env, и тест на него
// проверял бы переменные среды, а не правила конфигурации.

// valid — конфиг, проходящий проверку. Каждый тест портит ровно одно поле,
// чтобы видеть, какое именно правило сработало.
func valid() *Config {
	return &Config{
		BatchSize:            100,
		DBPoolMaxSize:        10,
		PartitionAhead:       3,
		EventsRetention:      12,
		UniqueRollupLookback: 3,
		OnlineRollupLookback: 3,
		OnlineWindow:         15 * time.Minute,
		AdminToken:           "секрет",
		Streams:              []string{"analytics:events"},
		Consumer:             "worker-1",
		DBPassword:           "пароль",
	}
}

func TestValidateAcceptsDefaults(t *testing.T) {
	if err := valid().Validate(); err != nil {
		t.Fatalf("конфиг по умолчанию должен приниматься: %v", err)
	}
}

func TestValidateRejectsZeroOnlineLookback(t *testing.T) {
	c := valid()
	c.OnlineRollupLookback = 0
	err := c.Validate()
	if err == nil {
		t.Fatal("нулевое окно дозаписи должно отвергаться")
	}
	if !strings.Contains(err.Error(), "ONLINE_ROLLUP_LOOKBACK_HOURS") {
		t.Errorf("ошибка должна называть переменную, получено: %v", err)
	}
}

// Окно больше часа превращает пик одновременных в охват под чужим именем —
// то же ограничение, что rollup.MaxOnlineWindow.
func TestValidateRejectsOnlineWindowOverHour(t *testing.T) {
	c := valid()
	c.OnlineWindow = 2 * time.Hour
	if err := c.Validate(); err == nil {
		t.Fatal("окно онлайна больше часа должно отвергаться")
	}
}

func TestValidateRejectsOnlineWindowUnderMinute(t *testing.T) {
	c := valid()
	c.OnlineWindow = 30 * time.Second
	if err := c.Validate(); err == nil {
		t.Fatal("окно онлайна меньше минуты должно отвергаться")
	}
}
