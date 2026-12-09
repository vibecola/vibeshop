package migrate

import (
	"strings"
	"testing"

	"github.com/buildshop/analytics"
)

// Обрамляющие BEGIN;/COMMIT; снимаются, чтобы транзакция была наша: оставленный
// COMMIT закоммитил бы её посреди файла, и отметка в schema_migrations уехала бы
// отдельной незащищённой операцией.
func TestStripOuterTransaction(t *testing.T) {
	in := "BEGIN;\n\nALTER TABLE events ADD COLUMN x INT;\n\nCOMMIT;\n"
	out := stripOuterTransaction(in)

	if strings.Contains(out, "BEGIN;") || strings.Contains(out, "COMMIT;") {
		t.Fatalf("обрамление не снято:\n%s", out)
	}
	if !strings.Contains(out, "ALTER TABLE events ADD COLUMN x INT;") {
		t.Fatalf("тело миграции потеряно:\n%s", out)
	}
	// Номера строк не сдвигаются — позиция из сообщения PostgreSQL должна
	// по-прежнему указывать на нужную строку файла.
	if got, want := len(strings.Split(out, "\n")), len(strings.Split(in, "\n")); got != want {
		t.Fatalf("число строк изменилось: %d вместо %d", got, want)
	}
}

func TestStripOuterTransactionLeavesUnwrappedFileAlone(t *testing.T) {
	in := "CREATE TABLE IF NOT EXISTS view_daily (day DATE);\n"
	if out := stripOuterTransaction(in); out != in {
		t.Fatalf("файл без обрамления изменён:\n%s", out)
	}
}

// Файл, который распоряжается транзакциями сам (COMMIT посреди, несколько
// BEGIN), не трогаем: он знает про них больше нас.
func TestStripOuterTransactionLeavesMultipleTransactionsAlone(t *testing.T) {
	for _, in := range []string{
		"BEGIN;\nSELECT 1;\nCOMMIT;\nBEGIN;\nSELECT 2;\nCOMMIT;\n",
		"COMMIT;\nSELECT 1;\nBEGIN;\n",
		"BEGIN;\nSELECT 1;\n",
	} {
		if out := stripOuterTransaction(in); out != in {
			t.Fatalf("файл со своими транзакциями изменён:\n%s", out)
		}
	}
}

// Встроенные миграции обязаны быть на месте и читаться: go:embed молча пустой
// FS не даёт, но папку легко переименовать, а узнать об этом лучше здесь, чем
// на деплое.
func TestEmbeddedMigrationsDiscoverable(t *testing.T) {
	files, err := discover(analytics.Migrations, "migrations")
	if err != nil {
		t.Fatalf("миграции не обнаружены: %v", err)
	}
	if len(files) < 5 {
		t.Fatalf("ожидалось не меньше пяти файлов, получено %v", files)
	}
	if files[0] != "001_initial_schema.sql" {
		t.Fatalf("порядок применения нарушен, первый файл: %s", files[0])
	}
	// Каждый файл должен читаться и что-то содержать: обрезанный embed
	// («matches no files» ловится компилятором, а вот пустой файл — нет).
	for _, name := range files {
		data, err := analytics.Migrations.ReadFile("migrations/" + name)
		if err != nil || len(data) == 0 {
			t.Fatalf("миграция %s не читается: %v (%d байт)", name, err, len(data))
		}
	}
}
