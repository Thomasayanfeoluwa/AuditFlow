output "aws_region" {
  value = var.aws_region
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "ecr_repository_name" {
  value = aws_ecr_repository.app.name
}

output "s3_bucket_name" {
  value = aws_s3_bucket.uploads.bucket
}

output "rds_endpoint" {
  value = aws_db_instance.main.endpoint
}

output "rds_identifier" {
  value = aws_db_instance.main.identifier
}

output "github_deploy_role_arn" {
  value = aws_iam_role.github_deploy.arn
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "ecs_task_security_group_id" {
  value = aws_security_group.ecs_tasks.id
}

output "staging_service_arn" {
  value = try(aws_ecs_express_gateway_service.staging[0].service_arn, null)
}

output "staging_endpoint" {
  value = try(aws_ecs_express_gateway_service.staging[0].ingress_paths[0].endpoint, null)
}

output "production_service_arn" {
  value = try(aws_ecs_express_gateway_service.production[0].service_arn, null)
}

output "production_endpoint" {
  value = try(aws_ecs_express_gateway_service.production[0].ingress_paths[0].endpoint, null)
}

output "sns_alerts_topic_arn" {
  value = aws_sns_topic.alerts.arn
}