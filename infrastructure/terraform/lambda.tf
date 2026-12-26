# ──────────────────────────────────────────────────────────────────────────────
# AWS Lambda & API Gateway (Zero-cost Serverless Backend)
# ──────────────────────────────────────────────────────────────────────────────

resource "aws_lambda_function" "api" {
  function_name = "${var.app_name}-api${local.env_suffix}"
  role          = aws_iam_role.lambda_exec.arn
  package_type  = "Image"
  image_uri     = var.backend_image

  # Max 15 minutes timeout to ensure long data fetching (like yfinance) isn't killed
  timeout     = 900
  memory_size = 3008

  environment {
    variables = {
      ENVIRONMENT                          = var.environment
      CONFIG_S3_BUCKET                     = aws_s3_bucket.config.bucket
      DYNAMODB_TABLE                       = aws_dynamodb_table.nexus.name
      GOOGLE_CLIENT_ID                     = var.google_client_id
      GOOGLE_CLIENT_SECRET                 = var.google_client_secret
      JWT_SECRET_KEY                       = var.jwt_secret_key
      SESSION_SECRET                       = var.session_secret
      DATA_PROVIDER                        = var.data_provider
      CAPITAL_DEMO_ENABLED                 = tostring(var.capital_demo_enabled)
      CAPITAL_DEMO_API_KEY                 = var.capital_demo_api_key
      CAPITAL_DEMO_IDENTIFIER              = var.capital_demo_identifier
      CAPITAL_DEMO_API_PASSWORD            = var.capital_demo_api_password
      CAPITAL_DEMO_ACCOUNT_ID              = var.capital_demo_account_id
      CAPITAL_DEMO_EXECUTION_ENABLED       = tostring(var.capital_demo_execution_enabled)
      OANDA_ENVIRONMENT                    = var.oanda_environment
      OANDA_ACCOUNT_ID                     = var.oanda_account_id
      OANDA_API_TOKEN                      = var.oanda_api_token
      OANDA_TRADING_ENVIRONMENT            = var.execution_environment
      LIVE_TRADING_ENABLED                 = tostring(var.live_trading_enabled)
      OANDA_TRADING_ACCOUNT_ID             = var.practice_account_id
      OANDA_TRADING_API_TOKEN              = var.practice_api_token
      AUTO_PRACTICE_ENABLED                = tostring(var.auto_practice_enabled)
      POSITION_MANAGEMENT_ENABLED          = tostring(var.position_management_enabled)
      PYRAMIDING_ENABLED                   = tostring(var.pyramiding_enabled)
      LIVE_POSITION_MANAGEMENT_ENABLED     = tostring(var.execution_environment == "live" && var.position_management_enabled)
      LIVE_PYRAMIDING_ENABLED              = tostring(var.execution_environment == "live" && var.pyramiding_enabled)
      PRACTICE_POSITION_MANAGEMENT_ENABLED = tostring(var.practice_position_management_enabled || (var.execution_environment == "practice" && var.position_management_enabled))
      PRACTICE_PYRAMIDING_ENABLED          = tostring(var.practice_pyramiding_enabled || (var.execution_environment == "practice" && var.pyramiding_enabled))
      FEATURE_SCANNER_ENABLED              = tostring(var.feature_scanner_enabled)
      FEATURE_POLICIES_ENABLED             = tostring(var.feature_policies_enabled)
      FEATURE_ALERTS_ENABLED               = tostring(var.feature_alerts_enabled)
      FEATURE_JOURNAL_ENABLED              = tostring(var.feature_journal_enabled)
      AUTOMATION_OWNER_ID                  = var.automation_owner_id
      AUTOMATION_RULE_ARN                  = aws_cloudwatch_event_rule.practice_automation.arn
      TWELVEDATA_API_KEY                   = var.twelvedata_api_key
      FMP_API_KEY                          = var.fmp_api_key
      NEWS_API_KEY                         = var.news_api_key
      TELEGRAM_BOT_TOKEN                   = var.telegram_bot_token
      TELEGRAM_CHAT_ID                     = var.telegram_chat_id
      FRONTEND_URL                         = var.domain_name != "" ? "https://${var.domain_name}" : "https://${aws_cloudfront_distribution.frontend_fixed.domain_name}"
      GOOGLE_REDIRECT_URI                  = var.domain_name != "" ? "https://${var.domain_name}/api/auth/callback" : "https://${aws_cloudfront_distribution.frontend_fixed.domain_name}/api/auth/callback"
      LOG_LEVEL                            = "INFO"
      BEDROCK_MODEL_ID                     = var.bedrock_model_id
      BEDROCK_REGION                       = var.aws_region
    }
  }

  lifecycle {
    precondition {
      condition     = !var.capital_demo_enabled || (trimspace(var.automation_owner_id) != "" && var.automation_owner_id != "global_default" && trimspace(var.capital_demo_api_key) != "" && trimspace(var.capital_demo_identifier) != "" && trimspace(var.capital_demo_api_password) != "" && trimspace(var.capital_demo_account_id) != "")
      error_message = "Capital demo read-only access requires an explicit owner and all four dedicated Capital demo secrets."
    }
    precondition {
      condition     = !var.position_management_enabled || (trimspace(var.automation_owner_id) != "" && var.automation_owner_id != "global_default" && (var.execution_environment == "live" ? (var.oanda_environment == "live" && var.oanda_account_id != "" && var.oanda_api_token != "") : (var.practice_account_id != "" && var.practice_api_token != "")))
      error_message = "Position management requires an explicit owner and matching environment credentials."
    }
    precondition {
      condition     = !var.pyramiding_enabled || var.position_management_enabled
      error_message = "Pyramiding requires position management."
    }
    precondition {
      condition     = !var.auto_practice_enabled || (trimspace(var.automation_owner_id) != "" && var.automation_owner_id != "global_default" && var.practice_account_id != "" && var.practice_api_token != "")
      error_message = "Practice automation requires an explicit owner and dedicated practice account credentials."
    }
    precondition {
      condition     = !var.live_trading_enabled || (var.oanda_environment == "live" && trimspace(var.automation_owner_id) != "" && var.automation_owner_id != "global_default" && var.oanda_account_id != "" && var.oanda_api_token != "")
      error_message = "Live execution requires an explicit owner and dedicated live credentials; demo and live execution remain separately authorized."
    }
    precondition {
      condition     = !var.practice_position_management_enabled || (trimspace(var.automation_owner_id) != "" && var.automation_owner_id != "global_default" && var.practice_account_id != "" && var.practice_api_token != "")
      error_message = "Demo position management requires an explicit owner and dedicated demo credentials."
    }
    precondition {
      condition     = !var.practice_pyramiding_enabled || var.practice_position_management_enabled
      error_message = "Demo pyramiding requires demo position management."
    }
  }

  tags = {
    Name        = "${var.app_name}-api"
    Environment = var.environment
  }
}

# ──────────────────────────────────────────────────────────────────────────────
# HTTP API Gateway (v2) — Maps endpoints to Lambda
# ──────────────────────────────────────────────────────────────────────────────
resource "aws_apigatewayv2_api" "http_api" {
  name          = "${var.app_name}-http-api${local.env_suffix}"
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = ["*"]
    allow_methods = ["*"]
    allow_headers = ["*"]
  }
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http_api.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.http_api.id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

# Ensure all routes proxy directly to the FastAPI Mangum handler
resource "aws_apigatewayv2_route" "proxy" {
  api_id    = aws_apigatewayv2_api.http_api.id
  route_key = "ANY /{proxy+}"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

# Allow API gateway to invoke Lambda
resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowExecutionFromAPIGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http_api.execution_arn}/*/*"
}

# ──────────────────────────────────────────────────────────────────────────────
# Scheduled EventBridge to replace apscheduler
# ──────────────────────────────────────────────────────────────────────────────
resource "aws_cloudwatch_event_rule" "practice_automation" {
  name                = "${var.app_name}-practice-automation${local.env_suffix}"
  description         = "Check explicitly armed account-bound one-shot trading plans every minute"
  schedule_expression = "rate(1 minute)"
  state               = (var.live_trading_enabled || var.auto_practice_enabled || var.position_management_enabled || var.practice_position_management_enabled) ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "practice_automation" {
  rule      = aws_cloudwatch_event_rule.practice_automation.name
  target_id = "PracticeAutomation"
  arn       = aws_lambda_function.api.arn

  retry_policy {
    maximum_event_age_in_seconds = 60
    maximum_retry_attempts       = 0
  }
}

resource "aws_lambda_permission" "practice_automation" {
  statement_id  = "AllowPracticeAutomationSchedule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.practice_automation.arn
}

resource "aws_cloudwatch_event_rule" "hourly_analysis" {
  name                = "${var.app_name}-5min-analysis${local.env_suffix}"
  description         = "Trigger market analysis every 5 minutes"
  schedule_expression = "rate(5 minutes)"
}

resource "aws_cloudwatch_event_target" "lambda_target" {
  rule      = aws_cloudwatch_event_rule.hourly_analysis.name
  target_id = "TriggerLambdaAnalysis"
  arn       = aws_lambda_function.api.arn

  # Mangum handler expects an API Gateway v2 event payload. We mock an HTTP GET request to /api/analyze here!
  input = jsonencode({
    "version" : "2.0",
    "routeKey" : "GET /api/analyze",
    "rawPath" : "/api/analyze",
    "rawQueryString" : "",
    "headers" : {
      "host" : "localhost",
      "x-internal-trigger" : "scheduler"
    },
    "requestContext" : {
      "http" : {
        "method" : "GET",
        "path" : "/api/analyze",
        "sourceIp" : "127.0.0.1"
      }
    },
    "isBase64Encoded" : false
  })
}

resource "aws_lambda_permission" "eventbridge" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.hourly_analysis.arn
}

# ──────────────────────────────────────────────────────────────────────────────
# Intraday Signal Scanner — runs every 15 minutes via EventBridge
# Calls POST /api/signals/scan to detect EMA/MACD crossovers on 15m/1H/4H
# ──────────────────────────────────────────────────────────────────────────────
resource "aws_cloudwatch_event_rule" "signal_scan" {
  name                = "${var.app_name}-signal-scan${local.env_suffix}"
  description         = "Run intraday signal scan every 15 minutes"
  schedule_expression = "rate(15 minutes)"
  state               = var.feature_scanner_enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "signal_scan_target" {
  rule      = aws_cloudwatch_event_rule.signal_scan.name
  target_id = "TriggerSignalScan"
  arn       = aws_lambda_function.api.arn

  input = jsonencode({
    "version" : "2.0",
    "routeKey" : "POST /api/signals/scan",
    "rawPath" : "/api/signals/scan",
    "rawQueryString" : "",
    "headers" : {
      "host" : "localhost",
      "x-internal-trigger" : "signal-scanner",
      "content-type" : "application/json"
    },
    "requestContext" : {
      "http" : {
        "method" : "POST",
        "path" : "/api/signals/scan",
        "sourceIp" : "127.0.0.1"
      }
    },
    "body" : "{}",
    "isBase64Encoded" : false
  })
}

resource "aws_lambda_permission" "eventbridge_signal_scan" {
  statement_id  = "AllowSignalScanFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.signal_scan.arn
}

# ──────────────────────────────────────────────────────────────────────────────
# Weekly AI Analyst — generates the read-only Bedrock/template report every
# Monday 06:00 UTC via POST /api/analyst/weekly (SRS V0.2 AI-FR-13)
# ──────────────────────────────────────────────────────────────────────────────
resource "aws_cloudwatch_event_rule" "weekly_analyst" {
  name                = "${var.app_name}-weekly-analyst${local.env_suffix}"
  description         = "Generate weekly AI analyst report every Monday 06:00 UTC"
  schedule_expression = "cron(0 6 ? * MON *)"
}

resource "aws_cloudwatch_event_target" "weekly_analyst_target" {
  rule      = aws_cloudwatch_event_rule.weekly_analyst.name
  target_id = "TriggerWeeklyAnalyst"
  arn       = aws_lambda_function.api.arn

  input = jsonencode({
    "version" : "2.0",
    "routeKey" : "POST /api/analyst/weekly",
    "rawPath" : "/api/analyst/weekly",
    "rawQueryString" : "",
    "headers" : {
      "host" : "localhost",
      "x-internal-trigger" : "analyst",
      "content-type" : "application/json"
    },
    "requestContext" : {
      "http" : {
        "method" : "POST",
        "path" : "/api/analyst/weekly",
        "sourceIp" : "127.0.0.1"
      }
    },
    "body" : "{}",
    "isBase64Encoded" : false
  })
}

resource "aws_lambda_permission" "eventbridge_weekly_analyst" {
  statement_id  = "AllowWeeklyAnalystFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.weekly_analyst.arn
}
