# Generates frontend/.env with the API Gateway URL.
resource "local_file" "frontend_env" { 
  filename = "${path.module}/../frontend/.env"

  content = <<-EOF
VITE_API_BASE_URL=${aws_apigatewayv2_api.http.api_endpoint}
EOF
}