.PHONY: install dev worker up down test health stats list-jobs

install:
	pip install -r requirements.txt
	playwright install chromium

dev:
	uvicorn app.main:app --reload --port 8000

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api

health:
	curl -s http://localhost:8000/health | python -m json.tool

stats:
	curl -s http://localhost:8000/queue/stats | python -m json.tool

list-jobs:
	curl -s http://localhost:8000/queue/jobs | python -m json.tool

# Submit async job
test:
	@echo "Submitting job..."
	@JOB_ID=$$(curl -s -X POST http://localhost:8000/check \
		-H 'Content-Type: application/json' \
		-d '{"policy_url":"https://stripe.com/docs/treasury/marketing-treasury","target_url":"https://mercury.com"}' \
		| python -c "import sys, json; print(json.load(sys.stdin)['job_id'])"); \
	echo "Job ID: $$JOB_ID"; \
	echo ""; \
	echo "Polling for results (every 2s for 60s)..."; \
	for i in {1..30}; do \
		curl -s http://localhost:8000/check/$$JOB_ID | python -m json.tool; \
		STATUS=$$(curl -s http://localhost:8000/check/$$JOB_ID | python -c "import sys, json; print(json.load(sys.stdin)['status'])"); \
		if [ "$$STATUS" = "completed" ] || [ "$$STATUS" = "failed" ]; then \
			echo ""; \
			echo "✓ Job finished with status: $$STATUS"; \
			break; \
		fi; \
		sleep 2; \
	done

# Submit sync job (blocks)
test-sync:
	curl -X POST http://localhost:8000/check/sync \
		-H 'Content-Type: application/json' \
		-d '{"policy_url":"https://stripe.com/docs/treasury/marketing-treasury","target_url":"https://mercury.com"}' \
		| python -m json.tool

# Test with custom URLs
test-custom:
	@read -p "Policy URL: " POLICY; \
	read -p "Target URL: " TARGET; \
	JOB_ID=$$(curl -s -X POST http://localhost:8000/check \
		-H 'Content-Type: application/json' \
		-d "{\"policy_url\": \"$$POLICY\", \"target_url\": \"$$TARGET\"}" \
		| python -c "import sys, json; print(json.load(sys.stdin)['job_id'])"); \
	echo "Job: $$JOB_ID"; \
	curl -s http://localhost:8000/check/$$JOB_ID | python -m json.tool