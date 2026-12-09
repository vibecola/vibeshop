// Package queue — потребление задач из Redis Stream video_posts:transcode_jobs.
//
// Продюсер — api-server, VideoPostService.confirm_upload через
// app/video_enqueue.py: XADD {video_post_id, source_url}. Consumer group живёт
// на этой стороне: api-server про неё ничего не знает и знать не должен.
//
// Три способа получить работу, в порядке приоритета при старте цикла:
//  1. ReadPending  — свои незаакнутые сообщения ("0"): воркер перезапустился
//     посреди задачи, эти сообщения принадлежат ему и никто их не заберёт,
//     пока не истечёт ClaimMinIdle.
//  2. Claim        — XAUTOCLAIM: сообщения умершего консьюмера, простоявшие
//     дольше ClaimMinIdle.
//  3. ReadNew      — XREADGROUP ">" с блокировкой: собственно новые задачи.
package queue

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"time"

	"github.com/redis/go-redis/v9"
)

type Job struct {
	// MessageID — id сообщения в стриме, нужен для XACK.
	MessageID   string
	VideoPostID int
	SourceURL   string
	// Заголовки трассы того, кто поставил задачу (api-server кладёт их полями
	// sentry_trace/sentry_baggage, NEC-589). Пустые — задачу поставил фоновый
	// реапер или старый api-server: воркер начнёт свою трассу.
	SentryTrace   string
	SentryBaggage string
}

type Consumer struct {
	rdb      *redis.Client
	stream   string
	group    string
	consumer string
}

func New(redisURL, stream, group, consumer string) (*Consumer, error) {
	opts, err := redis.ParseURL(redisURL)
	if err != nil {
		return nil, fmt.Errorf("некорректный REDIS_URL: %w", err)
	}
	return &Consumer{
		rdb:      redis.NewClient(opts),
		stream:   stream,
		group:    group,
		consumer: consumer,
	}, nil
}

func (c *Consumer) Close() error { return c.rdb.Close() }

func (c *Consumer) Ping(ctx context.Context) error { return c.rdb.Ping(ctx).Err() }

// EnsureGroup создаёт consumer group, если её ещё нет.
//
// MKSTREAM обязателен: воркер штатно поднимается раньше первой загрузки видео,
// и без него XGROUP CREATE упал бы на несуществующем ключе. Стартовый id "0"
// (а не "$") — чтобы задачи, уже лежащие в стриме на момент первого запуска
// группы, не потерялись: "$" отдал бы только то, что придёт ПОСЛЕ.
func (c *Consumer) EnsureGroup(ctx context.Context) error {
	err := c.rdb.XGroupCreateMkStream(ctx, c.stream, c.group, "0").Err()
	if err != nil && !isBusyGroup(err) {
		return fmt.Errorf("не удалось создать consumer group %s: %w", c.group, err)
	}
	return nil
}

func isBusyGroup(err error) bool {
	return err != nil && err.Error() == "BUSYGROUP Consumer Group name already exists"
}

// ReadNew блокируется до появления новой задачи или до block-таймаута.
// Пустой результат без ошибки — это норма (таймаут), а не сбой.
func (c *Consumer) ReadNew(ctx context.Context, count int, block time.Duration) ([]Job, error) {
	return c.read(ctx, ">", count, block)
}

// ReadPending отдаёт сообщения, уже доставленные ЭТОМУ консьюмеру и не
// заакнутые — то есть работу, брошенную предыдущим воплощением процесса.
func (c *Consumer) ReadPending(ctx context.Context, count int) ([]Job, error) {
	return c.read(ctx, "0", count, 0)
}

func (c *Consumer) read(ctx context.Context, id string, count int, block time.Duration) ([]Job, error) {
	res, err := c.rdb.XReadGroup(ctx, &redis.XReadGroupArgs{
		Group:    c.group,
		Consumer: c.consumer,
		Streams:  []string{c.stream, id},
		Count:    int64(count),
		Block:    block,
	}).Result()
	if errors.Is(err, redis.Nil) {
		return nil, nil // таймаут блокировки — задач нет
	}
	if err != nil {
		return nil, err
	}

	var jobs []Job
	for _, stream := range res {
		for _, msg := range stream.Messages {
			job, parseErr := parse(msg)
			if parseErr != nil {
				// Битое сообщение не должно вечно крутиться в pending и
				// блокировать XAUTOCLAIM: транскодировать его нельзя ни
				// сейчас, ни при повторе, поэтому просто акаем и забываем.
				_ = c.Ack(ctx, msg.ID)
				continue
			}
			jobs = append(jobs, job)
		}
	}
	return jobs, nil
}

// Claim забирает сообщения, слишком долго висящие в pending у других
// консьюмеров — их владелец, скорее всего, умер, не дойдя до XACK.
//
// Это не дублирует реапер в api-server, а закрывает другую дыру: реапер
// возвращает в очередь запись, застрявшую в processing (и кладёт НОВОЕ
// сообщение), а XAUTOCLAIM разбирает старое, которое иначе осталось бы в
// pending навсегда и медленно раздувало PEL.
func (c *Consumer) Claim(ctx context.Context, count int, minIdle time.Duration) ([]Job, error) {
	msgs, _, err := c.rdb.XAutoClaim(ctx, &redis.XAutoClaimArgs{
		Stream:   c.stream,
		Group:    c.group,
		Consumer: c.consumer,
		MinIdle:  minIdle,
		Start:    "0-0",
		Count:    int64(count),
	}).Result()
	if errors.Is(err, redis.Nil) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}

	var jobs []Job
	for _, msg := range msgs {
		job, parseErr := parse(msg)
		if parseErr != nil {
			_ = c.Ack(ctx, msg.ID)
			continue
		}
		jobs = append(jobs, job)
	}
	return jobs, nil
}

func (c *Consumer) Ack(ctx context.Context, messageID string) error {
	return c.rdb.XAck(ctx, c.stream, c.group, messageID).Err()
}

func parse(msg redis.XMessage) (Job, error) {
	rawID, ok := msg.Values["video_post_id"].(string)
	if !ok {
		return Job{}, fmt.Errorf("сообщение %s без video_post_id", msg.ID)
	}
	id, err := strconv.Atoi(rawID)
	if err != nil {
		return Job{}, fmt.Errorf("сообщение %s: некорректный video_post_id %q", msg.ID, rawID)
	}
	sourceURL, ok := msg.Values["source_url"].(string)
	if !ok || sourceURL == "" {
		return Job{}, fmt.Errorf("сообщение %s без source_url", msg.ID)
	}
	trace, _ := msg.Values["sentry_trace"].(string)
	baggage, _ := msg.Values["sentry_baggage"].(string)
	return Job{
		MessageID: msg.ID, VideoPostID: id, SourceURL: sourceURL,
		SentryTrace: trace, SentryBaggage: baggage,
	}, nil
}
