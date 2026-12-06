
-- ==========================================
-- PROJETO VIAMUNDO - BANCO DE DADOS
-- ==========================================

CREATE DATABASE IF NOT EXISTS viamundo
CHARACTER SET utf8mb4
COLLATE utf8mb4_unicode_ci;

USE viamundo;

-- ==========================================
-- 1. USUARIOS
-- ==========================================

CREATE TABLE usuarios (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    senha_hash VARCHAR(255) NOT NULL,
    perfil ENUM('usuario', 'administrador')
        DEFAULT 'usuario',
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ==========================================
-- 2. CATEGORIAS
-- ==========================================

CREATE TABLE categorias (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nome VARCHAR(80) NOT NULL UNIQUE
) ENGINE=InnoDB;

-- ==========================================
-- 3. PONTOS TURISTICOS
-- ==========================================

CREATE TABLE pontos_turisticos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    usuario_id INT NOT NULL,
    nome VARCHAR(150) NOT NULL,
    descricao TEXT NOT NULL,
    foto VARCHAR(255) NOT NULL,
    uf CHAR(2) NOT NULL,
    cidade VARCHAR(100) NOT NULL,
    codigo_ibge INT,
    latitude DECIMAL(10,7) NOT NULL,
    longitude DECIMAL(10,7) NOT NULL,

    status ENUM('Pendente', 'Aprovado', 'Rejeitado')
        DEFAULT 'Pendente',

    administrador_id INT DEFAULT NULL,
    motivo_rejeicao TEXT DEFAULT NULL,

    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    analisado_em TIMESTAMP NULL DEFAULT NULL,

    KEY idx_pontos_status_localidade_data (status, uf, cidade, criado_em),

    CONSTRAINT fk_ponto_usuario
        FOREIGN KEY (usuario_id)
        REFERENCES usuarios(id),

    CONSTRAINT fk_ponto_administrador
        FOREIGN KEY (administrador_id)
        REFERENCES usuarios(id),

    CONSTRAINT chk_latitude
        CHECK (latitude BETWEEN -90 AND 90),

    CONSTRAINT chk_longitude
        CHECK (longitude BETWEEN -180 AND 180)
) ENGINE=InnoDB;

-- ==========================================
-- 4. PONTO_CATEGORIA
-- RELACIONAMENTO N:N
-- ==========================================

CREATE TABLE ponto_categoria (
    ponto_id INT NOT NULL,
    categoria_id INT NOT NULL,

    PRIMARY KEY (ponto_id, categoria_id),
    KEY idx_ponto_categoria_categoria (categoria_id, ponto_id),

    CONSTRAINT fk_pc_ponto
        FOREIGN KEY (ponto_id)
        REFERENCES pontos_turisticos(id)
        ON DELETE CASCADE,

    CONSTRAINT fk_pc_categoria
        FOREIGN KEY (categoria_id)
        REFERENCES categorias(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ==========================================
-- 5. AVALIACOES
-- ==========================================

CREATE TABLE avaliacoes (
    id INT AUTO_INCREMENT PRIMARY KEY,
    usuario_id INT NOT NULL,
    ponto_id INT NOT NULL,
    estrelas TINYINT NOT NULL,
    comentario TEXT,
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    KEY idx_avaliacoes_ponto_data (ponto_id, criado_em),

    CONSTRAINT chk_estrelas
        CHECK (estrelas BETWEEN 1 AND 5),

    CONSTRAINT uk_avaliacao_usuario_ponto
        UNIQUE (usuario_id, ponto_id),

    CONSTRAINT fk_avaliacao_usuario
        FOREIGN KEY (usuario_id)
        REFERENCES usuarios(id),

    CONSTRAINT fk_avaliacao_ponto
        FOREIGN KEY (ponto_id)
        REFERENCES pontos_turisticos(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ==========================================
-- CATEGORIAS INICIAIS
-- ==========================================

INSERT INTO categorias (nome) VALUES
('Natureza'),
('Cultura'),
('História'),
('Lazer'),
('Religião');

-- ==========================================
-- VERIFICACAO
-- ==========================================

SHOW TABLES;

