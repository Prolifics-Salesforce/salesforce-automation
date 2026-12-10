# Salesforce Test Automation Framework

A modular Salesforce API automation framework built using
Python and Pytest.

## Technology Stack

- Python
- Pytest
- Requests
- Salesforce REST API
- Salesforce OAuth 2.0
- Allure Reporting

## Initial Setup

Create a virtual environment:

    python -m venv .venv

Activate on Windows:

    .venv\Scripts\activate

Install dependencies:

    pip install -r requirements.txt

Copy .env.example to .env and configure local
Salesforce credentials securely.

## Run Tests

Run all API tests:

    python -m pytest tests/api

Run Lead tests:

    python -m pytest tests/api/lead

Generate JUnit report:

    python -m pytest tests/api --junitxml=reports/results.xml

## Architecture

The framework separates:

- Authentication
- API communication
- Salesforce object services
- Metadata management
- Test data
- Validation
- Reporting

## Security

Never commit .env files, Salesforce credentials,
access tokens or private keys to Git.
