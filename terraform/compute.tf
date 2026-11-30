data "aws_ami" "amazon_linux" {
  most_recent = true
  owners      = ["137112412989"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_instance" "worker" {
  ami                         = data.aws_ami.amazon_linux.id
  instance_type               = var.worker_instance_type
  subnet_id                   = aws_subnet.private.id
  vpc_security_group_ids      = [aws_security_group.worker.id]
  iam_instance_profile        = aws_iam_instance_profile.worker.name
  associate_public_ip_address = false
  user_data_replace_on_change = true

  user_data = templatefile("${path.module}/worker-user-data.sh.tftpl", {
    bucket = aws_s3_bucket.data.id
    region = var.aws_region
  })

  root_block_device {
    volume_size           = 12
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  depends_on = [
    aws_vpc_endpoint.s3,
    aws_vpc_endpoint.ssm,
    aws_vpc_endpoint.ssmmessages,
    aws_vpc_endpoint.ec2messages,
    aws_vpc_endpoint.dynamodb,
    aws_s3_object.worker_script,
    aws_s3_object.worker_requirements,
    aws_s3_object.worker_model,
    aws_s3_object.worker_wheelhouse,
    aws_iam_role_policy_attachment.worker_ssm,
    aws_iam_role_policy.worker_s3,
    aws_iam_role_policy.worker_dynamodb
  ]

  tags = {
    Name = "${var.project_name}-worker"
  }
}
