// Package analytics держит только встроенные SQL-миграции.
//
// go:embed, а не чтение папки с диска: образ и набор миграций физически не могут
// разойтись, и раннеру не нужно знать, где он запущен (Python-версия вычисляла
// путь от __file__, что для скомпилированного бинарника смысла не имеет).
package analytics

import "embed"

//go:embed migrations/*.sql
var Migrations embed.FS
