FROM golang:1.24-alpine AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -o /out/email-verifier ./cmd/server

FROM alpine:3.21
RUN apk add --no-cache ca-certificates
WORKDIR /app
COPY --from=builder /out/email-verifier /usr/local/bin/email-verifier
ENV PORT=8081
ENV MOCK_SMTP_CHECK=true
EXPOSE 8081
ENTRYPOINT ["/usr/local/bin/email-verifier"]
