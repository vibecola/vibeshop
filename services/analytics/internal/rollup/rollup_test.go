package rollup

import (
	"context"
	"strings"
	"testing"
)

// Окно меньше суток бессмысленно: события доезжают из офлайн-очереди клиента с
// опозданием, и пересчёт «за сегодня с утра» дал бы заведомо неполный охват.
// Проверяется до похода в БД, поэтому pool здесь не нужен.
func TestUniquesRejectsTooSmallWindow(t *testing.T) {
	for _, days := range []int{0, -1} {
		if _, err := Uniques(context.Background(), nil, days); err == nil {
			t.Fatalf("окно %d должно быть отвергнуто", days)
		}
	}
}

// Пересчёт обязан ПЕРЕЗАПИСЫВАТЬ значения, а не прибавлять: уникальные не
// складываются, и второй проход по тому же дню удвоил бы охват.
func TestUniquesSQLOverwritesInsteadOfAdding(t *testing.T) {
	if !strings.Contains(uniquesSQL, "devices     = EXCLUDED.devices") {
		t.Fatal("DO UPDATE должен перезаписывать devices значением EXCLUDED")
	}
	if strings.Contains(uniquesSQL, "unique_daily.devices +") {
		t.Fatal("прибавление недопустимо: уникальные не складываются")
	}
}

// accounts перезаписывается вместе с остальными: колонка новая (миграция 019),
// и прибавление здесь было бы той же ошибкой, что и у devices.
func TestUniquesSQLOverwritesAccounts(t *testing.T) {
	if !strings.Contains(uniquesSQL, "accounts    = EXCLUDED.accounts") {
		t.Fatal("DO UPDATE должен перезаписывать accounts значением EXCLUDED")
	}
	if strings.Contains(uniquesSQL, "unique_daily.accounts +") {
		t.Fatal("прибавление недопустимо: уникальные не складываются")
	}
}

// Мобильный аккаунт считается из attributes, а НЕ из колонки user_id: там
// лежат id из mydb, другая последовательность. Слив их, мы получили бы одного
// несуществующего человека вместо двух разных.
func TestUniquesSQLCountsAccountsFromAttributes(t *testing.T) {
	if !strings.Contains(uniquesSQL, "count(DISTINCT attributes ->> 'account_id')") {
		t.Fatal("accounts должен считаться из attributes->>'account_id'")
	}
}
