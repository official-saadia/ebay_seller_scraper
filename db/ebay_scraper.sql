-- eBay Scraper Database Setup
-- Run this script to create the required database and tables
-- Usage: mysql -u your_db_user -p < ebay_scraper.sql

CREATE DATABASE IF NOT EXISTS ebay_scraper;
USE ebay_scraper;

CREATE TABLE IF NOT EXISTS `categories` (
  `id`                          INT            NOT NULL AUTO_INCREMENT,
  `category`                    VARCHAR(255)   DEFAULT NULL,
  `category_sanitized`          VARCHAR(255)   DEFAULT NULL,
  `main_subcategory`            VARCHAR(255)   DEFAULT NULL,
  `main_subcategory_sanitized`  VARCHAR(255)   DEFAULT NULL,
  `subcategory`                 VARCHAR(255)   DEFAULT NULL,
  `subcategory_sanitized`       VARCHAR(255)   DEFAULT NULL,
  `subcategory_link`            VARCHAR(512)   DEFAULT NULL,
  `is_active`                   TINYINT        NOT NULL DEFAULT '1',
  `stage`                       INT            DEFAULT NULL,
  `status`                      VARCHAR(255)   DEFAULT NULL,
  `started_at`                  DATETIME       DEFAULT NULL,
  `completed_at`                DATETIME       DEFAULT NULL,
  `instance_id`                 VARCHAR(255)   DEFAULT NULL,
  `last_processed_link`         VARCHAR(512)   DEFAULT NULL,
  `total_records`               VARCHAR(100)   DEFAULT NULL,
  `total_scraped`               INT            DEFAULT '0',
  `remarks`                     VARCHAR(255)   DEFAULT NULL,
  `retries`                     INT            DEFAULT '0',
  `parent_id`                   INT            DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `is_active_idx`   (`is_active`)          USING BTREE,
  KEY `status_idx`      (`status`)             USING BTREE,
  KEY `stage_idx`       (`stage`)              USING BTREE,
  KEY `instance_id_idx` (`instance_id`)        USING BTREE,
  KEY `category_idx`    (`category_sanitized`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
