package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/cqian7145-cyber/crm/services/email-verifier/internal/verifier"
)

type verifyRequest struct {
	Email string `json:"email"`
}

type batchVerifyRequest struct {
	Emails []string `json:"emails"`
}

type batchVerifyResponse struct {
	Results []verifier.VerifyResponse `json:"results"`
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func envBool(key string, fallback bool) bool {
	val := strings.TrimSpace(strings.ToLower(os.Getenv(key)))
	if val == "" {
		return fallback
	}
	return val == "true" || val == "1" || val == "yes"
}

func envInt(key string, fallback int) int {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback
	}
	n, err := strconv.Atoi(val)
	if err != nil {
		return fallback
	}
	return n
}

func buildMux(svc *verifier.Service) *http.ServeMux {
	mux := http.NewServeMux()

	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{
			"status":          "ok",
			"service":         "email-verifier",
			"mock_smtp_check": envBool("MOCK_SMTP_CHECK", true),
		})
	})

	mux.HandleFunc("POST /v1/verify", func(w http.ResponseWriter, r *http.Request) {
		var req verifyRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON payload"})
			return
		}
		if strings.TrimSpace(req.Email) == "" {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "email is required"})
			return
		}
		writeJSON(w, http.StatusOK, svc.Verify(req.Email))
	})

	mux.HandleFunc("POST /v1/verify/batch", func(w http.ResponseWriter, r *http.Request) {
		var req batchVerifyRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON payload"})
			return
		}
		if len(req.Emails) > 200 {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "maximum 200 emails per batch"})
			return
		}
		writeJSON(w, http.StatusOK, batchVerifyResponse{
			Results: svc.VerifyBatch(req.Emails),
		})
	})

	return mux
}

func main() {
	port := strings.TrimSpace(os.Getenv("PORT"))
	if port == "" {
		port = "8081"
	}

	cfg := verifier.Config{
		MockSMTPCheck: envBool("MOCK_SMTP_CHECK", true),
		HelloDomain:   os.Getenv("SMTP_HELLO_DOMAIN"),
		FromAddress:   os.Getenv("SMTP_FROM_ADDRESS"),
		SMTPTimeout:   time.Duration(envInt("SMTP_TIMEOUT_SECONDS", 8)) * time.Second,
	}

	svc := verifier.NewService(cfg)
	srv := &http.Server{
		Addr:              ":" + port,
		Handler:           buildMux(svc),
		ReadHeaderTimeout: 10 * time.Second,
	}

	log.Printf("email-verifier listening on :%s (MOCK_SMTP_CHECK=%v)", port, cfg.MockSMTPCheck)
	if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatalf("server failed: %v", err)
	}
}
