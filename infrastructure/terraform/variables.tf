variable "aws_region" {
  description = "AWS region to deploy to"
  type        = string
  default     = "ap-southeast-1"
}

variable "aws_account_id" {
  description = "AWS Account ID"
  type        = string
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "production"
}

variable "app_name" {
  description = "Application name prefix"
  type        = string
  default     = "market-analyser"
}

variable "backend_image" {
  description = "Full ECR image URI for the backend (with tag)"
  type        = string
}

variable "backend_cpu" {
  description = "Fargate CPU units for backend (256 = 0.25 vCPU)"
  type        = number
  default     = 256
}

variable "backend_memory" {
  description = "Fargate memory (MB) for backend"
  type        = number
  default     = 512
}

variable "backend_desired_count" {
  description = "Number of Fargate tasks to run"
  type        = number
  default     = 1
}

variable "backend_port" {
  description = "Port the backend FastAPI app listens on"
  type        = number
  default     = 8000
}

variable "availability_zones" {
  description = "List of AZs to use (use 1 to minimize costs)"
  type        = list(string)
  default     = ["ap-southeast-1a", "ap-southeast-1b"]
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "domain_name" {
  description = "Custom domain name (e.g., app.yourdomain.com)"
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "ARN of the ACM certificate in us-east-1 for the custom domain"
  type        = string
  default     = ""
}

# ──────────────────────────────────────────────────────────────────────────────
# Google Auth & Security
# ──────────────────────────────────────────────────────────────────────────────

variable "google_client_id" {
  description = "Google OAuth Client ID"
  type        = string
  default     = ""
}

variable "google_client_secret" {
  description = "Google OAuth Client Secret"
  type        = string
  sensitive   = true
  default     = ""
}

variable "jwt_secret_key" {
  description = "Secret key for JWT generation (keep this safe!)"
  type        = string
  sensitive   = true
  default     = ""
}

variable "session_secret" {
  description = "Secret key for OAuth session management"
  type        = string
  sensitive   = true
  default     = "market-analyser-session-secret-key-change-it"
}

variable "data_provider" {
  description = "Market-data provider: oanda or twelvedata"
  type        = string
  default     = "oanda"
}

variable "capital_demo_enabled" {
  description = "Enable owner-only Capital.com demo read-only connectivity; never enables trading"
  type        = bool
  default     = false
}

variable "capital_demo_api_key" {
  description = "Capital.com demo API key, supplied through deployment secrets"
  type        = string
  sensitive   = true
  default     = ""
}

variable "capital_demo_identifier" {
  description = "Capital.com demo login identifier, supplied through deployment secrets"
  type        = string
  sensitive   = true
  default     = ""
}

variable "capital_demo_api_password" {
  description = "Capital.com custom API-key password, not the website password"
  type        = string
  sensitive   = true
  default     = ""
}

variable "capital_demo_account_id" {
  description = "Expected active Capital.com USD demo CFD account ID"
  type        = string
  sensitive   = true
  default     = ""
}

variable "capital_demo_execution_enabled" {
  description = "Enable owner-only Capital.com demo market-order entries; demo account only, never live"
  type        = bool
  default     = false
}

variable "auto_practice_enabled" {
  description = "Enable the practice execution switch and scheduled automation worker; never enables live orders"
  type        = bool
  default     = false
}

variable "execution_environment" {
  description = "Default OANDA environment for legacy callers; GUI and worker use explicit per-account environments"
  type        = string
  default     = "live"
  validation {
    condition     = contains(["practice", "live"], var.execution_environment)
    error_message = "Execution environment must be practice or live."
  }
}

variable "live_trading_enabled" {
  description = "Explicit live-money execution switch; keep false until separately authorised for deployment"
  type        = bool
  default     = false
}

variable "position_management_enabled" {
  description = "Explicitly enable authorized managed-position exits; remains independent of new-entry execution"
  type        = bool
  default     = false
}

variable "pyramiding_enabled" {
  description = "Enable explicitly authorized campaign additions after non-live validation"
  type        = bool
  default     = false
}

variable "practice_position_management_enabled" {
  description = "Enable authorized demo-only position management independently of live management"
  type        = bool
  default     = false
}

variable "practice_pyramiding_enabled" {
  description = "Enable authorized demo-only campaign additions after practice validation"
  type        = bool
  default     = false
}

variable "feature_scanner_enabled" {
  description = "Enable optional scanner UI, API, polling and scheduled scans"
  type        = bool
  default     = false
}

variable "feature_policies_enabled" {
  description = "Enable the optional scanner policy editor and API, not execution risk controls"
  type        = bool
  default     = false
}

variable "feature_alerts_enabled" {
  description = "Enable optional browser and legacy signal notifications"
  type        = bool
  default     = false
}

variable "feature_journal_enabled" {
  description = "Enable the optional manual trade journal, not the execution audit ledger"
  type        = bool
  default     = false
}

variable "automation_owner_id" {
  description = "Exact authenticated user subject allowed to manage the selected execution account"
  type        = string
  default     = ""
}

variable "practice_account_id" {
  description = "Dedicated OANDA practice account ID, separate from market-data credentials"
  type        = string
  sensitive   = true
  default     = ""
}

variable "practice_api_token" {
  description = "Dedicated OANDA practice API token, configured through deployment secrets"
  type        = string
  sensitive   = true
  default     = ""
}

variable "oanda_environment" {
  description = "OANDA API environment: live or practice"
  type        = string
  default     = "live"
}

variable "oanda_account_id" {
  description = "OANDA live account ID"
  type        = string
  sensitive   = true
  default     = ""
}

variable "oanda_api_token" {
  description = "OANDA personal access token"
  type        = string
  sensitive   = true
  default     = ""
}

variable "twelvedata_api_key" {
  description = "Twelve Data API Key"
  type        = string
  sensitive   = true
  default     = ""
}

variable "fmp_api_key" {
  description = "Financial Modeling Prep API Key"
  type        = string
  sensitive   = true
  default     = ""
}

variable "news_api_key" {
  description = "NewsAPI.org API Key for market news sentiment"
  type        = string
  sensitive   = true
  default     = ""
}

variable "telegram_bot_token" {
  description = "Telegram Bot API token for trade signal alerts"
  type        = string
  sensitive   = true
  default     = ""
}

variable "telegram_chat_id" {
  description = "Telegram chat/channel ID to receive trade alerts"
  type        = string
  sensitive   = true
  default     = ""
}

variable "bedrock_model_id" {
  description = "Bedrock model ID for the weekly AI analyst report"
  type        = string
  default     = "us.anthropic.claude-3-5-haiku-20241022-v1:0"
}
