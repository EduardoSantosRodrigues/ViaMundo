USE viamundo;

SET @index_exists = (
    SELECT COUNT(*)
    FROM information_schema.statistics
    WHERE table_schema = DATABASE()
      AND table_name = 'pontos_turisticos'
      AND index_name = 'idx_pontos_status_localidade_data'
);
SET @sql = IF(
    @index_exists = 0,
    'CREATE INDEX idx_pontos_status_localidade_data ON pontos_turisticos (status, uf, cidade, criado_em)',
    'SELECT 1'
);
PREPARE viamundo_index_stmt FROM @sql;
EXECUTE viamundo_index_stmt;
DEALLOCATE PREPARE viamundo_index_stmt;

SET @index_exists = (
    SELECT COUNT(*)
    FROM information_schema.statistics
    WHERE table_schema = DATABASE()
      AND table_name = 'ponto_categoria'
      AND index_name = 'idx_ponto_categoria_categoria'
);
SET @sql = IF(
    @index_exists = 0,
    'CREATE INDEX idx_ponto_categoria_categoria ON ponto_categoria (categoria_id, ponto_id)',
    'SELECT 1'
);
PREPARE viamundo_index_stmt FROM @sql;
EXECUTE viamundo_index_stmt;
DEALLOCATE PREPARE viamundo_index_stmt;

SET @index_exists = (
    SELECT COUNT(*)
    FROM information_schema.statistics
    WHERE table_schema = DATABASE()
      AND table_name = 'avaliacoes'
      AND index_name = 'idx_avaliacoes_ponto_data'
);
SET @sql = IF(
    @index_exists = 0,
    'CREATE INDEX idx_avaliacoes_ponto_data ON avaliacoes (ponto_id, criado_em)',
    'SELECT 1'
);
PREPARE viamundo_index_stmt FROM @sql;
EXECUTE viamundo_index_stmt;
DEALLOCATE PREPARE viamundo_index_stmt;
