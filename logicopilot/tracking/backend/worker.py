"""Run the Container Tracking worker: python worker.py (pm2 <prefix>-tracking, started by deploy.sh
when deploy.env has RUN_TRACKING=1). Reads TRACKING_DATABASE_URL and REDIS_URL from the environment,
else from logicopilot/backend/.env."""
from tracking.engine.worker import main

if __name__ == "__main__":
    main()
