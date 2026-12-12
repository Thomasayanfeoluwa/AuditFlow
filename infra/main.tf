terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.71"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = "Ledgewise"
      ManagedBy = "Terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  azs             = slice(data.aws_availability_zones.available.names, 0, 2)
  ecr_image_uri   = "${aws_ecr_repository.app.repository_url}:${var.initial_image_tag}"
  optional_secret_keys = toset([
    for k, v in nonsensitive(var.optional_secrets) : k if trimspace(v) != ""
  ])
}

# -----------------------------------------------------------------------------
# Networking: VPC with 2 Public Subnets (ECS, zero NAT Gateway) + 2 Private Subnets (RDS)
# -----------------------------------------------------------------------------

resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project_name}-vpc" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.project_name}-igw" }
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index + 1)
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = true

  tags = { Name = "${var.project_name}-public-${local.azs[count.index]}" }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index + 11)
  availability_zone = local.azs[count.index]

  tags = { Name = "${var.project_name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${var.project_name}-public-rt" }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.project_name}-private-rt" }
}

resource "aws_route_table_association" "private" {
  count          = 2
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

resource "aws_security_group" "ecs_tasks" {
  name        = "${var.project_name}-ecs-tasks-sg"
  description = "Outbound internet access for ECS Fargate tasks (Express Mode adds ALB ingress)"
  vpc_id      = aws_vpc.main.id

  egress {
    description = "HTTPS/DB outbound from ECS tasks"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project_name}-ecs-tasks-sg" }
}

resource "aws_security_group" "rds" {
  name        = "${var.project_name}-rds-sg"
  description = "Allow PostgreSQL access only from ECS tasks"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "PostgreSQL from ECS tasks"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs_tasks.id]
  }

  tags = { Name = "${var.project_name}-rds-sg" }
}

# -----------------------------------------------------------------------------
# Private Encrypted S3 Bucket (Uploads & Exports)
# -----------------------------------------------------------------------------

resource "aws_s3_bucket" "uploads" {
  bucket        = "${var.project_name}-uploads-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = { Name = "${var.project_name}-uploads" }
}

resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket                  = aws_s3_bucket.uploads.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  rule {
    id     = "expire-old-uploads"
    status = "Enabled"

    filter {
      prefix = "uploads/"
    }

    expiration {
      days = var.retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 7
    }
  }
}

# -----------------------------------------------------------------------------
# Private Encrypted RDS PostgreSQL 16 (pgvector ready)
# -----------------------------------------------------------------------------

resource "aws_db_subnet_group" "main" {
  name       = "${var.project_name}-db-subnets"
  subnet_ids = aws_subnet.private[*].id

  tags = { Name = "${var.project_name}-db-subnets" }
}

resource "random_password" "db_master" {
  length  = 32
  special = false
}

resource "random_password" "auth_secret" {
  length  = 48
  special = false
}

resource "aws_db_instance" "main" {
  identifier              = "${var.project_name}-postgres"
  engine                  = "postgres"
  engine_version          = "16"
  instance_class          = var.rds_instance_class
  allocated_storage       = 20
  max_allocated_storage   = 30
  storage_type            = "gp3"
  storage_encrypted       = true
  db_name                 = "ledgewise_staging"
  username                = "ledgewise"
  password                = random_password.db_master.result
  db_subnet_group_name    = aws_db_subnet_group.main.name
  vpc_security_group_ids  = [aws_security_group.rds.id]
  publicly_accessible     = false
  multi_az                = false
  backup_retention_period = 1 # AWS Free Plan max automated backup retention (raise to 7+ on Paid plan)
  auto_minor_version_upgrade = true
  skip_final_snapshot     = true
  deletion_protection     = false

  tags = { Name = "${var.project_name}-postgres" }
}

# -----------------------------------------------------------------------------
# ECR Container Registry
# -----------------------------------------------------------------------------

resource "aws_ecr_repository" "app" {
  name                 = var.project_name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }

  tags = { Name = "${var.project_name}-ecr" }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep last 10 images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 10
      }
      action = { type = "expire" }
    }]
  })
}

# -----------------------------------------------------------------------------
# SSM Parameter Store (Secrets & Runtime Config)
# -----------------------------------------------------------------------------

resource "aws_ssm_parameter" "db_url_staging" {
  name      = "/${var.project_name}/staging/DATABASE_URL"
  type      = "SecureString"
  overwrite = true
  value     = "postgresql+psycopg://${aws_db_instance.main.username}:${random_password.db_master.result}@${aws_db_instance.main.address}:${aws_db_instance.main.port}/ledgewise_staging?sslmode=require"
}

resource "aws_ssm_parameter" "db_url_production" {
  name      = "/${var.project_name}/production/DATABASE_URL"
  type      = "SecureString"
  overwrite = true
  value     = "postgresql+psycopg://${aws_db_instance.main.username}:${random_password.db_master.result}@${aws_db_instance.main.address}:${aws_db_instance.main.port}/ledgewise_prod?sslmode=require"
}

resource "aws_ssm_parameter" "auth_secret" {
  name      = "/${var.project_name}/shared/AUTH_SECRET"
  type      = "SecureString"
  overwrite = true
  value     = random_password.auth_secret.result
}

resource "aws_ssm_parameter" "creator_email" {
  name      = "/${var.project_name}/shared/CREATOR_EMAIL"
  type      = "SecureString"
  overwrite = true
  value     = var.creator_email
}

resource "aws_ssm_parameter" "creator_password" {
  name      = "/${var.project_name}/shared/CREATOR_PASSWORD"
  type      = "SecureString"
  overwrite = true
  value     = var.creator_password
}

resource "aws_ssm_parameter" "cors_origins" {
  name      = "/${var.project_name}/shared/CORS_ORIGINS"
  type      = "String"
  overwrite = true
  value     = var.cors_origins
}

resource "aws_ssm_parameter" "optional" {
  for_each  = local.optional_secret_keys
  name      = "/${var.project_name}/shared/${each.key}"
  type      = "SecureString"
  overwrite = true
  value     = var.optional_secrets[each.key]
}

# -----------------------------------------------------------------------------
# IAM Roles (ECS Execution, Infrastructure, Task, and GitHub Actions OIDC)
# -----------------------------------------------------------------------------

resource "aws_iam_role" "ecs_execution" {
  name = "${var.project_name}-ecs-execution-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_execution_managed" {
  role       = aws_iam_role.ecs_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "ecs_execution_ssm" {
  name = "${var.project_name}-ssm-read"
  role = aws_iam_role.ecs_execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["ssm:GetParameters", "ssm:GetParameter"]
      Resource = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter/${var.project_name}/*"
    }]
  })
}

resource "aws_iam_role" "ecs_infrastructure" {
  name = "${var.project_name}-ecs-express-infra-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_infrastructure_managed" {
  role       = aws_iam_role.ecs_infrastructure.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices"
}

resource "aws_iam_role" "ecs_task" {
  name = "${var.project_name}-ecs-task-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "ecs_task_s3" {
  name = "${var.project_name}-s3-uploads"
  role = aws_iam_role.ecs_task.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.uploads.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/*"
      }
    ]
  })
}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1", "1c58a3a8518e8759bf075b76b750d4f2df264fcd"]
}

resource "aws_iam_role" "github_deploy" {
  name = "${var.project_name}-github-deploy-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        }
        StringLike = {
          # Match both classic and post-July-2026 GitHub OIDC sub formats (owner@id/repo@id)
          "token.actions.githubusercontent.com:sub" = [
            "repo:${var.github_repo}:*",
            "repo:Thomasayanfeoluwa@179270478/AuditFlow@1464051806:*"
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github_deploy_least_privilege" {
  name = "${var.project_name}-github-deploy-policy"
  role = aws_iam_role.github_deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:CompleteLayerUpload",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
          "ecr:BatchGetImage",
          "ecr:DescribeImages"
        ]
        Resource = aws_ecr_repository.app.arn
      },
      {
        Effect = "Allow"
        Action = [
          "ecs:UpdateExpressGatewayService",
          "ecs:DescribeExpressGatewayService",
          "ecs:ListTagsForResource",
          "ecs:DescribeClusters",
          "ecs:RunTask",
          "ecs:DescribeTasks",
          "ecs:DescribeTaskDefinition",
          "ecs:RegisterTaskDefinition"
        ]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = ["iam:PassRole"]
        Resource = [
          aws_iam_role.ecs_execution.arn,
          aws_iam_role.ecs_task.arn,
          aws_iam_role.ecs_infrastructure.arn
        ]
      }
    ]
  })
}

# -----------------------------------------------------------------------------
# ECS Cluster, Log Groups, VPC Migration Task Definitions & Express Mode Services
# -----------------------------------------------------------------------------

resource "aws_ecs_cluster" "main" {
  name = "${var.project_name}-cluster"
}

resource "aws_cloudwatch_log_group" "staging" {
  name              = "/ecs/${var.project_name}-staging"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "production" {
  name              = "/ecs/${var.project_name}-production"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "migrator" {
  name              = "/ecs/${var.project_name}-migrator"
  retention_in_days = 14
}

resource "aws_ecs_task_definition" "migrator_staging" {
  family                   = "${var.project_name}-staging-migrator"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([{
    name      = "migrator"
    image     = local.ecr_image_uri
    essential = true
    command   = ["alembic", "upgrade", "head"]
    secrets = [
      { name = "DATABASE_URL", valueFrom = aws_ssm_parameter.db_url_staging.arn },
      { name = "AUTH_SECRET", valueFrom = aws_ssm_parameter.auth_secret.arn },
      { name = "CREATOR_EMAIL", valueFrom = aws_ssm_parameter.creator_email.arn },
      { name = "CREATOR_PASSWORD", valueFrom = aws_ssm_parameter.creator_password.arn }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.migrator.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "staging"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "migrator_production" {
  family                   = "${var.project_name}-production-migrator"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([{
    name      = "migrator"
    image     = local.ecr_image_uri
    essential = true
    command = [
      "sh",
      "-c",
      "python -c \"import os,psycopg; from urllib.parse import urlparse,urlunparse; raw=os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://',1); p=urlparse(raw); adm=urlunparse(p._replace(path='/postgres')); db=p.path.lstrip('/'); c=psycopg.connect(adm,autocommit=True); r=c.execute('SELECT 1 FROM pg_database WHERE datname=%s',(db,)).fetchone(); r or c.execute(f'CREATE DATABASE \\\"{db}\\\"'); c.close()\" && alembic upgrade head"
    ]
    secrets = [
      { name = "DATABASE_URL", valueFrom = aws_ssm_parameter.db_url_production.arn },
      { name = "AUTH_SECRET", valueFrom = aws_ssm_parameter.auth_secret.arn },
      { name = "CREATOR_EMAIL", valueFrom = aws_ssm_parameter.creator_email.arn },
      { name = "CREATOR_PASSWORD", valueFrom = aws_ssm_parameter.creator_password.arn }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.migrator.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "production"
      }
    }
  }])
}

resource "aws_ecs_express_gateway_service" "staging" {
  count = var.deploy_ecs_services ? 1 : 0

  service_name            = "${var.project_name}-staging"
  cluster                 = aws_ecs_cluster.main.name
  execution_role_arn      = aws_iam_role.ecs_execution.arn
  infrastructure_role_arn = aws_iam_role.ecs_infrastructure.arn
  task_role_arn           = aws_iam_role.ecs_task.arn
  health_check_path       = "/health"
  cpu                     = var.ecs_cpu
  memory                  = var.ecs_memory

  primary_container {
    image          = local.ecr_image_uri
    container_port = 8000

    aws_logs_configuration {
      log_group         = aws_cloudwatch_log_group.staging.name
      log_stream_prefix = "ecs"
    }

    environment {
      name  = "ENVIRONMENT"
      value = "staging"
    }
    environment {
      name  = "STORAGE_BACKEND"
      value = "s3"
    }
    environment {
      name  = "S3_BUCKET"
      value = aws_s3_bucket.uploads.bucket
    }
    environment {
      name  = "AWS_REGION"
      value = var.aws_region
    }

    secret {
      name       = "DATABASE_URL"
      value_from = aws_ssm_parameter.db_url_staging.arn
    }
    secret {
      name       = "AUTH_SECRET"
      value_from = aws_ssm_parameter.auth_secret.arn
    }
    secret {
      name       = "CREATOR_EMAIL"
      value_from = aws_ssm_parameter.creator_email.arn
    }
    secret {
      name       = "CREATOR_PASSWORD"
      value_from = aws_ssm_parameter.creator_password.arn
    }
    secret {
      name       = "CORS_ORIGINS"
      value_from = aws_ssm_parameter.cors_origins.arn
    }

    dynamic "secret" {
      for_each = aws_ssm_parameter.optional
      content {
        name       = secret.key
        value_from = secret.value.arn
      }
    }
  }

  network_configuration {
    subnets         = aws_subnet.public[*].id
    security_groups = [aws_security_group.ecs_tasks.id]
  }

  scaling_target {
    min_task_count            = 1
    max_task_count            = 2
    auto_scaling_metric       = "AVERAGE_CPU"
    auto_scaling_target_value = 70
  }

  lifecycle {
    ignore_changes = [
      network_configuration[0].security_groups,
      primary_container[0].image,
    ]
  }

  depends_on = [
    aws_iam_role_policy_attachment.ecs_execution_managed,
    aws_iam_role_policy.ecs_execution_ssm,
    aws_iam_role_policy_attachment.ecs_infrastructure_managed,
    aws_iam_role_policy.ecs_task_s3,
  ]
}

resource "aws_ecs_express_gateway_service" "production" {
  count = var.deploy_ecs_services ? 1 : 0

  service_name            = "${var.project_name}-production"
  cluster                 = aws_ecs_cluster.main.name
  execution_role_arn      = aws_iam_role.ecs_execution.arn
  infrastructure_role_arn = aws_iam_role.ecs_infrastructure.arn
  task_role_arn           = aws_iam_role.ecs_task.arn
  health_check_path       = "/health"
  cpu                     = var.ecs_cpu
  memory                  = var.ecs_memory

  primary_container {
    image          = local.ecr_image_uri
    container_port = 8000

    aws_logs_configuration {
      log_group         = aws_cloudwatch_log_group.production.name
      log_stream_prefix = "ecs"
    }

    environment {
      name  = "ENVIRONMENT"
      value = "production"
    }
    environment {
      name  = "STORAGE_BACKEND"
      value = "s3"
    }
    environment {
      name  = "S3_BUCKET"
      value = aws_s3_bucket.uploads.bucket
    }
    environment {
      name  = "AWS_REGION"
      value = var.aws_region
    }

    secret {
      name       = "DATABASE_URL"
      value_from = aws_ssm_parameter.db_url_production.arn
    }
    secret {
      name       = "AUTH_SECRET"
      value_from = aws_ssm_parameter.auth_secret.arn
    }
    secret {
      name       = "CREATOR_EMAIL"
      value_from = aws_ssm_parameter.creator_email.arn
    }
    secret {
      name       = "CREATOR_PASSWORD"
      value_from = aws_ssm_parameter.creator_password.arn
    }
    secret {
      name       = "CORS_ORIGINS"
      value_from = aws_ssm_parameter.cors_origins.arn
    }

    dynamic "secret" {
      for_each = aws_ssm_parameter.optional
      content {
        name       = secret.key
        value_from = secret.value.arn
      }
    }
  }

  network_configuration {
    subnets         = aws_subnet.public[*].id
    security_groups = [aws_security_group.ecs_tasks.id]
  }

  scaling_target {
    min_task_count            = 1
    max_task_count            = 2
    auto_scaling_metric       = "AVERAGE_CPU"
    auto_scaling_target_value = 70
  }

  lifecycle {
    ignore_changes = [
      network_configuration[0].security_groups,
      primary_container[0].image,
    ]
  }

  # Serialized creation lets staging & production share one Express Mode ALB
  depends_on = [
    aws_ecs_express_gateway_service.staging,
    aws_iam_role_policy_attachment.ecs_execution_managed,
    aws_iam_role_policy.ecs_execution_ssm,
    aws_iam_role_policy_attachment.ecs_infrastructure_managed,
    aws_iam_role_policy.ecs_task_s3,
  ]
}

# -----------------------------------------------------------------------------
# CloudWatch Alarms & SNS Alerts (Zero-cost Log Metric Filters + ECS Crash Alerts)
# -----------------------------------------------------------------------------

resource "aws_sns_topic" "alerts" {
  name = "${var.project_name}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_log_metric_filter" "production_errors" {
  name           = "${var.project_name}-production-errors"
  log_group_name = aws_cloudwatch_log_group.production.name
  pattern = "{ $.level = \"ERROR\" }"

  metric_transformation {
    name      = "ProductionErrorCount"
    namespace = "Ledgewise/Application"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "production_errors" {
  alarm_name          = "${var.project_name}-production-errors-alarm"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = aws_cloudwatch_log_metric_filter.production_errors.metric_transformation[0].name
  namespace           = aws_cloudwatch_log_metric_filter.production_errors.metric_transformation[0].namespace
  period              = 60
  statistic           = "Sum"
  threshold           = 1
  alarm_description   = "Triggers when Ledgewise production logs an ERROR or HTTP 500"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_event_rule" "ecs_task_failure" {
  name        = "${var.project_name}-ecs-task-stopped"
  description = "Alert when an ECS task in ledgewise-cluster stops with a non-zero exit code"

  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn    = [aws_ecs_cluster.main.arn]
      lastStatus    = ["STOPPED"]
      desiredStatus = ["STOPPED"]
      containers = {
        exitCode = [{ anything-but = 0 }]
      }
    }
  })
}

resource "aws_cloudwatch_event_target" "ecs_task_failure_sns" {
  rule      = aws_cloudwatch_event_rule.ecs_task_failure.name
  target_id = "send-to-sns"
  arn       = aws_sns_topic.alerts.arn
}

resource "aws_sns_topic_policy" "allow_events" {
  arn = aws_sns_topic.alerts.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudWatchAlarms"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alerts.arn
      },
      {
        Sid       = "AllowEventBridge"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alerts.arn
      }
    ]
  })
}