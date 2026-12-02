resource "aws_db_subnet_group" "app" {
  name       = "${local.name}-app"
  subnet_ids = aws_subnet.database[*].id
}

resource "aws_db_parameter_group" "app" {
  name_prefix = "${local.name}-postgres17-"
  family      = "postgres17"
  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot" # a static parameter; AWS stores it this way
  }
  lifecycle {
    create_before_destroy = true
  }
}

# Single-AZ db.t4g.micro for the demo. The password is created and rotated by RDS in Secrets Manager;
# the host reads it at start-up.
resource "aws_db_instance" "app" {
  identifier                  = "${local.name}-app"
  engine                      = "postgres"
  engine_version              = "17"
  auto_minor_version_upgrade  = false
  instance_class              = "db.t4g.micro"
  allocated_storage           = 20
  storage_type                = "gp3"
  storage_encrypted           = true
  db_name                     = "movemint"
  username                    = "movemint_admin"
  manage_master_user_password = true
  db_subnet_group_name        = aws_db_subnet_group.app.name
  parameter_group_name        = aws_db_parameter_group.app.name
  vpc_security_group_ids      = [aws_security_group.database.id]
  availability_zone           = data.aws_subnet.public.availability_zone
  publicly_accessible         = false
  multi_az                    = false
  backup_retention_period     = 1 # the free plan allows at most 1 day
  copy_tags_to_snapshot       = true
  deletion_protection         = !var.teardown
  # Destroying the instance always leaves this snapshot: the restore source (DEPLOYMENT.md, app restore).
  # Each teardown names its own snapshot (final_snapshot_name), so earlier ones are kept.
  skip_final_snapshot       = false
  final_snapshot_identifier = coalesce(var.final_snapshot_name, "${local.name}-app-final")
  delete_automated_backups  = var.teardown
  snapshot_identifier       = var.restore_db_snapshot
  apply_immediately         = true
  lifecycle {
    # Only read at creation: clearing the variable after a restore mustn't replace the database.
    ignore_changes = [snapshot_identifier]
  }
}
