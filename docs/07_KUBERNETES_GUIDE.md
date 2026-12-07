# ☸️ Kubernetes in Docker Deployment Guide

This guide explains how to leverage **Kubernetes inside Docker Desktop** to run the **Deriv & Binance Crypto AI Bot** with enterprise-grade resilience, declarative secrets, automatic pod self-healing, and zero-downtime rolling updates.

---

## 1. Why Run the Trading Bot in Kubernetes?

| Advantage | What it Solves in Quantitative Trading |
| :--- | :--- |
| **Self-Healing Pods** | If a WebSocket socket deadlocks or an event loop freezes, Kubernetes liveness probes detect the stall and restart the pod automatically within seconds. |
| **Anti-Duplication Strategy** | The `trade-execution-risk` engine is deployed with `replicas: 1` and `strategy: Recreate`. This prevents race conditions and guarantees that orders are never duplicated. |
| **Declarative Secrets** | Sensitive API keys (Binance, Deriv, Telegram) are stored in Kubernetes `Secret` resources rather than exposed in plaintext files. |
| **Zero-Downtime Updates** | The Web Gateway and Market Scanner pods can be updated seamlessly with zero disruption to active trade settlement. |
| **Resource Quotas** | Strict CPU and memory limits ensure background analytics cannot starve the execution and risk management engine. |

---

## 2. Step 1: Enable Kubernetes in Docker Desktop

Docker Desktop includes a fully-functional, single-node Kubernetes cluster that runs directly inside your local Docker VM:

1. Open **Docker Desktop**.
2. Click the **Settings** gear icon in the top right header.
3. Select **Kubernetes** from the left navigation panel.
4. Check the box **"Enable Kubernetes"**.
5. Click **"Apply & restart"**.
6. Wait 1-2 minutes until the small Kubernetes icon in the bottom-left corner of Docker Desktop turns **solid green**.
7. Verify connectivity in your terminal:
   ```bash
   kubectl cluster-info
   kubectl get nodes
   ```
   *(Node `docker-desktop` should report status `Ready`)*.

---

## 3. Step 2: Automated Single-Command Deployment

An automated deployment script is provided at [`scripts/k8s_deploy.ps1`](file:///c:/Users/user/Documents/trading/binance%20ai%20bot/scripts/k8s_deploy.ps1):

```powershell
.\scripts\k8s_deploy.ps1
```

This script automatically:
1. Validates cluster connectivity.
2. Builds the latest container images (`binanceaibot-trading-core:latest` and `binanceaibot-web-gateway:latest`).
3. Deploys all manifests using Kustomize (`kubectl apply -k k8s/`).
4. Waits for all pods and stateful sets to reach healthy `Running` state.
5. Displays the cluster status and Web Dashboard URL.

---

## 4. Manual Deployment via `kubectl`

If you prefer manual execution:

### 1. Build Container Images Locally
*(In Docker Desktop, images built locally are immediately available to Kubernetes without needing an external registry)*:
```bash
docker build -t binanceaibot-trading-core:latest -f docker/app.Dockerfile .
docker build -t binanceaibot-web-gateway:latest -f docker/web.Dockerfile .
```

### 2. Apply Manifests with Kustomize
```bash
kubectl apply -k k8s/
```

### 3. Check Pod Status
```bash
kubectl get pods -n trading-system -o wide
```

Expected output:
```text
NAME                                    READY   STATUS    RESTARTS   AGE
trade-analytics-7d8b5c9b-xxxxx          1/1     Running   0          45s
trade-core-599fd894-xxxxx               1/1     Running   0          45s
trade-execution-risk-687f8976-xxxxx     1/1     Running   0          45s
trade-gateway-7945d8b8-xxxxx            1/1     Running   0          45s
trade-postgres-0                        1/1     Running   0          60s
trade-redis-6644f475-xxxxx              1/1     Running   0          60s
```

---

## 5. Accessing the Web Dashboard

In Docker Desktop, the `trade-gateway` service is configured with `type: LoadBalancer`, which automatically maps port `8000` to your host machine:

👉 Open your browser at: **`http://localhost:8000`**

*(If port 8000 is occupied by another process, you can use port-forwarding to any custom port, e.g. 8080)*:
```bash
kubectl port-forward -n trading-system svc/trade-gateway 8080:8000
```

---

## 6. Daily Kubernetes Operations & Commands

### Streaming Real-Time Agent Logs
```bash
# Stream execution & risk engine logs
kubectl logs -n trading-system -l app=trade-execution-risk -f

# Stream market scanning & strategy logs
kubectl logs -n trading-system -l app=trade-core -f

# Stream online learning & Telegram alerts
kubectl logs -n trading-system -l app=trade-analytics -f

# Stream web gateway API requests
kubectl logs -n trading-system -l app=trade-gateway -f
```

### Restarting a Specific Agent
If you want to restart an agent cleanly:
```bash
kubectl rollout restart deployment/trade-execution-risk -n trading-system
```

### Triggering Emergency Kill-Switch via Pod Exec
```bash
kubectl exec -it -n trading-system deploy/trade-gateway -- python scripts/emergency_kill.py
```

### Deleting the Kubernetes Cluster Stack
To tear down the trading cluster while preserving database volumes:
```bash
kubectl delete -k k8s/
```
