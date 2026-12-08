-- Migration 041: Add icon field to categories
-- Stores Material Symbols icon name (e.g. 'home', 'category', 'chair')

ALTER TABLE mydb.categories ADD COLUMN icon VARCHAR(100);
