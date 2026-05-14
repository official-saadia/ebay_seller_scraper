import os
import mysql.connector
from mysql.connector import errorcode
from mysql.connector.pooling import MySQLConnectionPool


class MySQL:
    def __init__(self, logger=None, pool_size=5):
        self.config = {
            'user':              os.environ['DB_USER'],
            'password':          os.environ['DB_PASSWORD'],
            'host':              os.environ['DB_HOST'],
            'database':          os.environ['DB_NAME'],
            'raise_on_warnings': True
        }
        self.logger = logger
        self.conn   = None
        self._pool  = None

        try:
            self._pool = MySQLConnectionPool(
                pool_name="main",
                pool_size=pool_size,
                **self.config
            )
            if self.logger:
                self.logger.info(f"MySQL connection pool created (size={pool_size}).")
        except mysql.connector.Error as err:
            self._handle_connection_error(err)
            raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close_connection()
        return False   

    def get_connection(self):
        try:
            conn = self._pool.get_connection()
            if self.logger:
                self.logger.info("Borrowed connection from pool.")
            return conn
        except mysql.connector.Error as err:
            self._handle_connection_error(err)
            raise

    def check_and_reconnect(self):
        try:
            if self.conn and self.conn.is_connected():
                self.conn.ping(reconnect=True, attempts=3, delay=2)
                return self.conn
        except Exception:
            pass

        self.conn = None
        self.conn = self.get_connection()
        return self.conn

   
    def execute(self, query, params=None, fetch=False, dictionary=False):
        conn   = self.check_and_reconnect()
        cursor = conn.cursor(dictionary=dictionary)
        try:
            cursor.execute(query, params or ())
            result = cursor.fetchall() if fetch else None

            if not fetch:          
                conn.commit()

            if self.logger:
                try:
                    self.logger.info(f"Executed SQL: {cursor.statement}")
                except Exception:
                    self.logger.info(f"Executed SQL: {query} | Params: {params}")

            return result

        except Exception as err:
            if not fetch:
                conn.rollback()    
            if self.logger:
                self.logger.error(f"Query failed: {err}")
            raise

        finally:
            cursor.close()         

    
    def execute_transaction(self, queries):
        conn = self.check_and_reconnect()
        conn.start_transaction()
        cursor = conn.cursor()
        try:
            for query, params in queries:
                cursor.execute(query, params or ())

            conn.commit()
            if self.logger:
                self.logger.info(f"Transaction committed ({len(queries)} queries).")

        except Exception as err:
            conn.rollback()
            if self.logger:
                self.logger.error(f"Transaction rolled back: {err}")
            raise

        finally:
            cursor.close()

   
    def close_connection(self):
        """
        Return self.conn to the pool (does not destroy the pool).
        """
        if self.conn and self.conn.is_connected():
            self.conn.close()      
            self.conn = None
            if self.logger:
                self.logger.info("MySQL connection returned to pool.")

    
    def _handle_connection_error(self, err):
        if not self.logger:
            return
        if err.errno == errorcode.ER_BAD_DB_ERROR:
            self.logger.error("Database does not exist.")
        elif err.errno == errorcode.ER_ACCESS_DENIED_ERROR:
            self.logger.error("Access denied. Check username/password.")
        else:
            self.logger.error(f"MySQL Error: {err}")