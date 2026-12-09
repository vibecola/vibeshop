// Package queue — consumer-группа Redis Streams.
//
// Инкапсулирует создание групп, чтение пачками (XREADGROUP), подтверждение
// (XACK) и подрезку (XTRIM). О содержимом событий не знает ничего: разбор — в
// internal/events, запись — в internal/store.
//
// Три способа получить работу, в порядке приоритета при старте цикла:
//  1. ReadPending — свои незаакнутые сообщения ("0"): процесс перезапустился
//     или предыдущая запись в Postgres не удалась. Пока не истечёт ClaimMinIdle,
//     эти сообщения принадлежат нам и никто другой их не увидит.
//  2. Claim — XAUTOCLAIM: сообщения умершего консьюмера.
//  3. ReadNew — XREADGROUP ">" с блокировкой: собственно новые события.
//
// Первых двух в прежней Python-версии не было вовсе: она читала только ">", и
// пачка, на которой упала запись в Postgres, оставалась в PEL навсегда.
package queue

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

// Message — запись стрима: id для XACK и плоские строковые поля.
type Message struct {
	ID     string
	Fields map[string]string
}

// Batch — записи одного стрима. Имя стрима значимо: для *_view-стримов из него
// выводится entity_type.
type Batch struct {
	Stream   string
	Messages []Message
}

type Consumer struct {
	rdb      *redis.Client
	streams  []string
	group    string
	consumer string
	maxLen   int64
}

func New(redisURL string, streams []string, group, consumer string, maxLen int64) (*Consumer, error) {
	opts, err := redis.ParseURL(redisURL)
	if err != nil {
		return nil, fmt.Errorf("некорректный REDIS_URL: %w", err)
	}
	return &Consumer{
		rdb:      redis.NewClient(opts),
		streams:  streams,
		group:    group,
		consumer: consumer,
		maxLen:   maxLen,
	}, nil
}

func (c *Consumer) Close() error { return c.rdb.Close() }

func (c *Consumer) Ping(ctx context.Context) error { return c.rdb.Ping(ctx).Err() }

// EnsureGroups создаёт consumer-группы для всех стримов (идемпотентно).
//
// MKSTREAM обязателен: воркер штатно поднимается раньше первого события, и без
// него XGROUP CREATE упал бы на несуществующем ключе. Стартовый id "0" (а не
// "$") — чтобы события, уже лежащие в стриме на момент первого запуска группы,
// не потерялись: "$" отдал бы только то, что придёт ПОСЛЕ.
func (c *Consumer) EnsureGroups(ctx context.Context) error {
	for _, stream := range c.streams {
		err := c.rdb.XGroupCreateMkStream(ctx, stream, c.group, "0").Err()
		if err != nil && !isBusyGroup(err) {
			return fmt.Errorf("не удалось создать группу %s для стрима %s: %w", c.group, stream, err)
		}
	}
	return nil
}

func isBusyGroup(err error) bool {
	return err != nil && strings.Contains(err.Error(), "BUSYGROUP")
}

// ReadNew блокируется до появления новых событий или до block-таймаута.
// Пустой результат без ошибки — норма (таймаут), а не сбой.
func (c *Consumer) ReadNew(ctx context.Context, count int, block time.Duration) ([]Batch, error) {
	return c.read(ctx, ">", count, block)
}

// ReadPending отдаёт события, уже доставленные ЭТОМУ консьюмеру и не заакнутые,
// — то есть работу, брошенную предыдущим воплощением процесса или неудавшейся
// транзакцией.
func (c *Consumer) ReadPending(ctx context.Context, count int) ([]Batch, error) {
	return c.read(ctx, "0", count, 0)
}

func (c *Consumer) read(ctx context.Context, id string, count int, block time.Duration) ([]Batch, error) {
	// XREADGROUP хочет сначала все ключи, потом все id.
	args := make([]string, 0, len(c.streams)*2)
	args = append(args, c.streams...)
	for range c.streams {
		args = append(args, id)
	}

	res, err := c.rdb.XReadGroup(ctx, &redis.XReadGroupArgs{
		Group:    c.group,
		Consumer: c.consumer,
		Streams:  args,
		Count:    int64(count),
		Block:    block,
	}).Result()
	if errors.Is(err, redis.Nil) {
		// Блокирующее чтение истекло без новых записей — это норма.
		return nil, nil
	}
	if err != nil {
		return nil, err
	}

	batches := make([]Batch, 0, len(res))
	for _, stream := range res {
		if len(stream.Messages) == 0 {
			continue
		}
		batches = append(batches, Batch{
			Stream:   stream.Stream,
			Messages: convert(stream.Messages),
		})
	}
	return batches, nil
}

// Claim забирает сообщения, слишком долго висящие в pending у других
// консьюмеров: их владелец, скорее всего, умер, не дойдя до XACK. Без этого PEL
// растёт молча — стрим подрезается по MAXLEN, а записи о недоставленном нет.
func (c *Consumer) Claim(ctx context.Context, count int, minIdle time.Duration) ([]Batch, error) {
	var batches []Batch
	for _, stream := range c.streams {
		msgs, _, err := c.rdb.XAutoClaim(ctx, &redis.XAutoClaimArgs{
			Stream:   stream,
			Group:    c.group,
			Consumer: c.consumer,
			MinIdle:  minIdle,
			Start:    "0-0",
			Count:    int64(count),
		}).Result()
		if errors.Is(err, redis.Nil) {
			continue
		}
		if err != nil {
			return batches, fmt.Errorf("XAUTOCLAIM %s: %w", stream, err)
		}
		if len(msgs) == 0 {
			continue
		}
		batches = append(batches, Batch{Stream: stream, Messages: convert(msgs)})
	}
	return batches, nil
}

// Ack подтверждает обработку записей и подрезает стрим.
//
// XTRIM здесь, а не отдельным лупом: подрезать имеет смысл ровно там, где мы
// только что что-то обработали. MAXLEN ~ приблизительный — точная подрезка
// заставила бы Redis переписывать неполные узлы radix-дерева ради пары записей.
func (c *Consumer) Ack(ctx context.Context, stream string, ids []string) error {
	if len(ids) == 0 {
		return nil
	}
	if err := c.rdb.XAck(ctx, stream, c.group, ids...).Err(); err != nil {
		return err
	}
	return c.rdb.XTrimMaxLenApprox(ctx, stream, c.maxLen, 0).Err()
}

func convert(msgs []redis.XMessage) []Message {
	out := make([]Message, 0, len(msgs))
	for _, msg := range msgs {
		fields := make(map[string]string, len(msg.Values))
		for k, v := range msg.Values {
			if s, ok := v.(string); ok {
				fields[k] = s
			}
		}
		out = append(out, Message{ID: msg.ID, Fields: fields})
	}
	return out
}
