variable "aws_region" {
  description = "AWS region for all Ledgewise infrastructure"
  type        = string
  default     = "eu-north-1"
}

variable "project_name" {
  description = "Resource name prefix"
  type        = string
  default     = "ledgewise"
}

variable "github_repo" {
  description = "GitHub repository allowed to deploy via OIDC (owner/repo)"
  type        = string
  default     = "Thomasayanfeoluwa/AuditFlow"
}

variable "alert_email" {
  description = "Email address for CloudWatch / SNS operational alerts"
  type        = string
  default     = "buildwiththomas.dev@gmail.com"
}

variable "retention_days" {
  description = "Days before uploaded files in S3 expire"
  type        = number
  default     = 30
}

variable "rds_instance_class" {
  description = "RDS PostgreSQL instance class"
  type        = string
  default     = "db.t4g.micro"
}

variable "ecs_cpu" {
  description = "Fargate CPU units for ECS Express Mode (256 = 0.25 vCPU)"
  type        = string
  default     = "256"
}

variable "ecs_memory" {
  description = "Fargate memory in MiB for ECS Express Mode"
  type        = string
  default     = "1024"
}

variable "deploy_ecs_services" {
  description = "Set to true after the initial Docker image has been pushed to ECR"
  type        = bool
  default     = false
}

variable "initial_image_tag" {
  description = "Initial ECR image tag used when creating ECS Express Mode services"
  type        = string
  default     = "bootstrap"
}

variable "cors_origins" {
  description = "Comma-separated CORS origins allowed by the backend"
  type        = string
  default     = "http://localhost:5173"
}

variable "creator_email" {
  description = "Creator account email stored in SSM"
  type        = string
  sensitive   = true
}

variable "creator_password" {
  description = "Creator account password stored in SSM"
  type        = string
  sensitive   = true
}

variable "optional_secrets" {
  description = "Optional API/connector secrets to store in SSM Parameter Store and inject into ECS"
  type        = map(string)
  default     = {}
  sensitive   = true

  validation {
    condition = length(setintersection(
      keys(var.optional_secrets),
      ["DATABASE_URL", "AUTH_SECRET", "CREATOR_EMAIL", "CREATOR_PASSWORD", "STORAGE_BACKEND", "S3_BUCKET", "AWS_REGION", "CORS_ORIGINS", "ENVIRONMENT"]
    )) == 0
    error_message = "Do not place DATABASE_URL, AUTH_SECRET, CREATOR_EMAIL, CREATOR_PASSWORD, STORAGE_BACKEND, S3_BUCKET, AWS_REGION, CORS_ORIGINS, or ENVIRONMENT inside optional_secrets; Terraform manages them for AWS."
  }
}