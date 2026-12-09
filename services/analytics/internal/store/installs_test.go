package store

import (
	"testing"

	"github.com/buildshop/analytics/internal/installs"
)

// Дубли внутри одной пачки схлопываются по transaction_id: AppMetrica ретраит
// быстро, и два постбэка одной установки штатно приезжают в одном чтении
// стрима.
func TestDedupeByKeysTransactionID(t *testing.T) {
	got := dedupeByKeys([]installs.Install{
		{DeviceID: "d1", TransactionID: "t1"},
		{DeviceID: "d1", TransactionID: "t1"},
		{DeviceID: "d2", TransactionID: "t2"},
	})
	if len(got) != 2 {
		t.Fatalf("ожидалось две установки, получено %d", len(got))
	}
}

// click_id остаётся ключом для строк, приходящих без transaction_id.
func TestDedupeByKeysClickID(t *testing.T) {
	got := dedupeByKeys([]installs.Install{
		{DeviceID: "d1", ClickID: "c1"},
		{DeviceID: "d1", ClickID: "c1"},
		{DeviceID: "d2", ClickID: "c2"},
	})
	if len(got) != 2 {
		t.Fatalf("ожидалось две установки, получено %d", len(got))
	}
}

// Совпадения по ЛЮБОМУ из двух ключей достаточно: ретрай несёт оба, и если
// проверять только первый непустой, дубль с совпавшим click_id прошёл бы.
func TestDedupeByKeysEitherKeyMatches(t *testing.T) {
	got := dedupeByKeys([]installs.Install{
		{DeviceID: "d1", TransactionID: "t1", ClickID: "c1"},
		{DeviceID: "d1", TransactionID: "t2", ClickID: "c1"},
	})
	if len(got) != 1 {
		t.Fatalf("ожидалась одна установка, получено %d", len(got))
	}
}

// Установки, у которых пусты ОБА ключа, не схлопываются: того, по чему две
// разные установки можно объявить одной, у них нет. Это штатное состояние строк
// с Android, записанных до миграции 024.
func TestDedupeByKeysKeepsRowsWithoutKeys(t *testing.T) {
	got := dedupeByKeys([]installs.Install{
		{DeviceID: "d1"},
		{DeviceID: "d2"},
	})
	if len(got) != 2 {
		t.Fatalf("ожидалось две установки, получено %d", len(got))
	}
}
