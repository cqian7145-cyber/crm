package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/cqian7145-cyber/crm/services/email-verifier/internal/verifier"
)

func TestHTTPVerifyEndpoints(t *testing.T) {
	svc := verifier.NewService(verifier.Config{MockSMTPCheck: true})
	mux := buildMux(svc)

	// Single verify
	body := bytes.NewBufferString(`{"email":"catchall@sunpeaksolar.example.com"}`)
	req := httptest.NewRequest(http.MethodPost, "/v1/verify", body)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", rec.Code, rec.Body.String())
	}
	var single verifier.VerifyResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &single); err != nil {
		t.Fatalf("failed to decode single response: %v", err)
	}
	if !single.IsCatchAll || single.Status != verifier.StatusRisky {
		t.Fatalf("expected catch-all RISKY, got %+v", single)
	}

	// Batch verify
	batchBody := bytes.NewBufferString(`{"emails":["buyer@sunpeaksolar.example.com","temp@mailinator.com"]}`)
	req2 := httptest.NewRequest(http.MethodPost, "/v1/verify/batch", batchBody)
	rec2 := httptest.NewRecorder()
	mux.ServeHTTP(rec2, req2)

	if rec2.Code != http.StatusOK {
		t.Fatalf("expected 200 for batch, got %d", rec2.Code)
	}
	var batch batchVerifyResponse
	if err := json.Unmarshal(rec2.Body.Bytes(), &batch); err != nil {
		t.Fatalf("failed to decode batch response: %v", err)
	}
	if len(batch.Results) != 2 || batch.Results[0].Status != verifier.StatusValid || batch.Results[1].Status != verifier.StatusInvalid {
		t.Fatalf("unexpected batch results: %+v", batch.Results)
	}
}
