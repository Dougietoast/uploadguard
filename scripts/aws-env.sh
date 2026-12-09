#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Usage (run from the repo folder):   source scripts/aws-env.sh
#
# Terraform and Python read AWS credentials from environment variables.
# This hands them the login you already did with `aws login`, as TEMPORARY
# credentials (they expire - if you get "ExpiredToken", run `aws login`
# and then source this file again). Nothing is written to disk.
# -----------------------------------------------------------------------------

# Clear old exported credentials first, so the CLI uses your fresh login.
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION

export AWS_REGION="${AWS_REGION:-us-west-2}"

if creds="$(aws configure export-credentials --format env 2>&1)"; then
  eval "$creds"
  echo "AWS region:   $AWS_REGION"
  echo "Signed in as: $(aws sts get-caller-identity --query Arn --output text)"
else
  echo "Could not read your AWS login. Run 'aws login' first, then source this file again."
  echo "$creds"
fi
