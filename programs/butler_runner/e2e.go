package main

// 消息级端到端加密（AES-256-GCM + HKDF-SHA256）。
//
// 与 Python 端 butler/core/e2e_crypto.py 的信封格式完全兼容：
//
//	{"type":"enc","e2e":{v,alg,kid,ts,salt,nonce,ct}}
//
// 密钥由共享 runner token 经 HKDF-SHA256 派生：
//
//	key  = HKDF-SHA256(secret, salt, info="butler-e2e|v1|runner", length=32)
//	AAD  = "butler-e2e|v1|runner|<ts>|<kid>"
//	kid  = sha256(secret) 十六进制前 16 位
//
// 仅使用 Go 标准库，不新增第三方依赖。

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"time"
)

const (
	e2eEnvelopeVersion   = 1
	e2eAlgorithm         = "AES-256-GCM"
	e2eContext           = "runner"
	e2eTTLSeconds        = 300
	e2eFutureSkewSeconds = 60
	e2eSaltBytes         = 16
	e2eNonceBytes        = 12
)

// e2eEnvelope 与 Python encrypt_payload() 返回的信封字段一一对应。
type e2eEnvelope struct {
	V     int    `json:"v"`
	Alg   string `json:"alg"`
	Kid   string `json:"kid"`
	Ts    int64  `json:"ts"`
	Salt  string `json:"salt"`
	Nonce string `json:"nonce"`
	Ct    string `json:"ct"`
}

// e2eWireMessage 是 WebSocket 上的外层封装。
type e2eWireMessage struct {
	Type string       `json:"type"`
	E2E  *e2eEnvelope `json:"e2e,omitempty"`
}

// e2eTokenFingerprint 返回 token 的短指纹，用于标识密钥版本（不可逆）。
func e2eTokenFingerprint(secret string) string {
	sum := sha256.Sum256([]byte(secret))
	return hex.EncodeToString(sum[:])[:16]
}

// e2eDeriveKey 实现 HKDF-SHA256（RFC 5869），输出 32 字节 AES-256 密钥。
func e2eDeriveKey(secret string, salt []byte) []byte {
	info := []byte("butler-e2e|v1|" + e2eContext)

	// Extract: PRK = HMAC-SHA256(salt, IKM)
	extract := hmac.New(sha256.New, salt)
	extract.Write([]byte(secret))
	prk := extract.Sum(nil)

	// Expand: 32 字节 = 一个 SHA-256 块，T(1) = HMAC(PRK, info || 0x01)
	expand := hmac.New(sha256.New, prk)
	expand.Write(info)
	expand.Write([]byte{0x01})
	return expand.Sum(nil)
}

func e2eAAD(timestamp int64, kid string) []byte {
	return []byte(fmt.Sprintf("butler-e2e|v%d|%s|%d|%s", e2eEnvelopeVersion, e2eContext, timestamp, kid))
}

func e2eNewGCM(secret string, salt []byte) (cipher.AEAD, error) {
	key := e2eDeriveKey(secret, salt)
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	return cipher.NewGCM(block)
}

// e2eSeal 将任意 JSON 载荷封成 {"type":"enc","e2e":<信封>} 的线上字节。
func e2eSeal(payload interface{}) ([]byte, error) {
	if *authToken == "" {
		return nil, errors.New("E2E 密钥为空：缺少 runner token")
	}

	plaintext, err := json.Marshal(payload)
	if err != nil {
		return nil, fmt.Errorf("E2E 载荷序列化失败: %w", err)
	}

	salt := make([]byte, e2eSaltBytes)
	if _, err := rand.Read(salt); err != nil {
		return nil, fmt.Errorf("E2E 随机 salt 生成失败: %w", err)
	}
	nonce := make([]byte, e2eNonceBytes)
	if _, err := rand.Read(nonce); err != nil {
		return nil, fmt.Errorf("E2E 随机 nonce 生成失败: %w", err)
	}

	timestamp := time.Now().Unix()
	kid := e2eTokenFingerprint(*authToken)
	gcm, err := e2eNewGCM(*authToken, salt)
	if err != nil {
		return nil, err
	}

	ciphertext := gcm.Seal(nil, nonce, plaintext, e2eAAD(timestamp, kid))
	envelope := &e2eEnvelope{
		V:     e2eEnvelopeVersion,
		Alg:   e2eAlgorithm,
		Kid:   kid,
		Ts:    timestamp,
		Salt:  base64.StdEncoding.EncodeToString(salt),
		Nonce: base64.StdEncoding.EncodeToString(nonce),
		Ct:    base64.StdEncoding.EncodeToString(ciphertext),
	}
	return json.Marshal(e2eWireMessage{Type: "enc", E2E: envelope})
}

// e2eOpen 校验并解出 {"type":"enc","e2e":<信封>} 的内层 JSON 载荷。
func e2eOpen(wire []byte) ([]byte, error) {
	var wrapper e2eWireMessage
	if err := json.Unmarshal(wire, &wrapper); err != nil {
		return nil, fmt.Errorf("E2E 外层消息解析失败: %w", err)
	}
	if wrapper.Type != "enc" || wrapper.E2E == nil {
		return nil, errors.New("不是有效的 E2E 信封")
	}

	env := wrapper.E2E
	if env.V != e2eEnvelopeVersion || env.Alg != e2eAlgorithm {
		return nil, errors.New("E2E 信封版本或算法不受支持")
	}
	if *authToken == "" {
		return nil, errors.New("E2E 密钥为空：缺少 runner token")
	}

	kid := e2eTokenFingerprint(*authToken)
	if env.Kid != kid {
		return nil, errors.New("E2E 密钥不匹配")
	}

	now := time.Now().Unix()
	if env.Ts-now > e2eFutureSkewSeconds {
		return nil, errors.New("E2E 时间戳来自未来")
	}
	if now-env.Ts > e2eTTLSeconds {
		return nil, errors.New("E2E 信封已过期")
	}

	salt, err := base64.StdEncoding.DecodeString(env.Salt)
	if err != nil {
		return nil, fmt.Errorf("E2E salt 编码无效: %w", err)
	}
	nonce, err := base64.StdEncoding.DecodeString(env.Nonce)
	if err != nil {
		return nil, fmt.Errorf("E2E nonce 编码无效: %w", err)
	}
	ciphertext, err := base64.StdEncoding.DecodeString(env.Ct)
	if err != nil {
		return nil, fmt.Errorf("E2E 密文编码无效: %w", err)
	}

	gcm, err := e2eNewGCM(*authToken, salt)
	if err != nil {
		return nil, err
	}
	plaintext, err := gcm.Open(nil, nonce, ciphertext, e2eAAD(env.Ts, kid))
	if err != nil {
		return nil, errors.New("E2E 解密失败（密钥或密文不匹配）")
	}
	return plaintext, nil
}
