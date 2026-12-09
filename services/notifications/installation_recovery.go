package main

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/sha256"
	"encoding/base64"
	"errors"

	pb "buildshop/notifications/gen/notificationsv1"
	"google.golang.org/protobuf/proto"
)

var (
	errRegistrationKeyReused    = errors.New("ключ регистрации уже использован для другого запроса")
	errRegistrationKeyConfirmed = errors.New("первая регистрация уже подтверждена")
)

type installationRecovery struct {
	hash    [sha256.Size]byte
	aead    cipher.AEAD
	request []byte
}

func newInstallationRecovery(req *pb.RegisterInstallationRequest) (*installationRecovery, error) {
	raw, err := base64.RawURLEncoding.Strict().DecodeString(req.RegistrationKey)
	if err != nil || len(raw) != 32 || req.InstallationToken != "" {
		return nil, invalidRequest()
	}
	encryptionKey := sha256.Sum256(append([]byte("erablaga:push:registration:encryption:"), raw...))
	block, err := aes.NewCipher(encryptionKey[:])
	if err != nil {
		return nil, err
	}
	aead, err := cipher.NewGCMWithRandomNonce(block)
	if err != nil {
		return nil, err
	}
	// A retry can have a new observation time or refreshed session generation.
	request := proto.CloneOf(req)
	request.RegisteredAt, request.RegistrationKey, request.LoginGeneration = "", "", 0
	payload, err := proto.Marshal(request)
	if err != nil {
		return nil, invalidRequest()
	}
	return &installationRecovery{
		hash: sha256.Sum256(append([]byte("erablaga:push:registration:lookup:"), raw...)),
		aead: aead, request: payload,
	}, nil
}
