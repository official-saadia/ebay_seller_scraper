class CategoryRepository:
    def __init__(self, db, logger=None):
        self.db = db
        self.logger = logger

    def update_category(self, id, **kwargs):
        fields, values = [], []
        for key in [
            "status", "retries", "remarks", "started_at",
            "completed_at", "last_processed_link",
            "total_records", "total_scraped"
        ]:
            val = kwargs.get(key)
            if val is not None:
                fields.append(f"{key} = %s")
                values.append(val)

        if not fields:
            if self.logger:
                self.logger.info("⚠️ Nothing to update.")
            return

        values.append(id)
        query = f"UPDATE categories SET {', '.join(fields)} WHERE id = %s"

        self.db.execute(query, values)
        if self.logger:
            self.logger.info(f"✅ Updated ID {id}.")

    def get_active_categories(self, instance_id, stage, max_retries):
        query = """
        SELECT *
        FROM categories
        WHERE instance_id = %s
          AND stage = %s
          AND is_active = 1
          AND (status = 'NEW' OR status = 'IN_PROGRESS')
          AND retries <= %s
        """
        return self.db.execute(query, (instance_id, stage, max_retries), fetch=True, dictionary=True)

    def get_incomplete_categories(self, instance_id, stage):
        query = """
        SELECT *
        FROM categories
        WHERE instance_id = %s
          AND stage = %s
          AND is_active = 1
          AND status != 'COMPLETED'
        """
        return self.db.execute(query, (instance_id, stage), fetch=True, dictionary=True)
