// Package storage — работа с S3 (Yandex Object Storage).
//
// Ключи объектов детерминированы и выводятся из video_post_id
// (video-posts/{id}/hls/..., video-posts/{id}/poster_*.webp). Это не косметика:
// хендофф с api-server рассчитан на at-least-once, и два воркера, одновременно
// взявшие одно видео, обязаны писать в одни и те же объекты — иначе в бакете
// расходятся два результата, а в БД оказывается ссылка на любой из них.
package storage

import (
	"context"
	"fmt"
	"os"
	"path"
	"strings"
	"sync"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/feature/s3/manager"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

type Client struct {
	s3         *s3.Client
	downloader *manager.Downloader
	uploader   *manager.Uploader
	bucket     string
	publicBase string
}

func New(endpoint, region, bucket, accessKey, secretKey, publicBase string) *Client {
	cli := s3.New(s3.Options{
		Region:      region,
		Credentials: credentials.NewStaticCredentialsProvider(accessKey, secretKey, ""),
		// Yandex Object Storage требует path-style URL
		// (bucket в пути, а не в поддомене) — как и WAL-G в postgres-сервисе.
		UsePathStyle: true,
		BaseEndpoint: aws.String(endpoint),
	})
	return &Client{
		s3: cli,
		// Многочастная качалка: исходник до 1 ГБ, последовательное чтение одним
		// потоком на нём заметно медленнее. Размер части — компромисс с
		// памятью: качалка держит в куче по буферу на каждую часть в полёте,
		// то есть PartSize×Concurrency, и 8 МБ здесь стоят 32 МБ вместо 64,
		// не проигрывая по скорости на объёмах порядка сотен мегабайт.
		downloader: manager.NewDownloader(cli, func(d *manager.Downloader) {
			d.PartSize = 8 * 1024 * 1024
			d.Concurrency = 4
		}),
		// Заливаем в основном HLS-сегменты по несколько мегабайт — они уходят
		// одним PutObject, и многочастность там не включается вовсе.
		// Параллельность берётся не отсюда, а из числа файлов в полёте
		// (UploadMany), поэтому на файл хватает двух частей.
		uploader: manager.NewUploader(cli, func(u *manager.Uploader) {
			u.PartSize = 8 * 1024 * 1024
			u.Concurrency = 2
		}),
		bucket:     bucket,
		publicBase: strings.TrimRight(publicBase, "/"),
	}
}

// KeyFromURL превращает абсолютный URL из БД в ключ объекта.
//
// URL в проекте хранятся абсолютными и отдаются как есть — слоя
// to_absolute/to_relative больше нет. Поэтому единственное преобразование,
// которое здесь допустимо, — снять известный публичный префикс.
func (c *Client) KeyFromURL(url string) (string, error) {
	if !strings.HasPrefix(url, c.publicBase+"/") {
		return "", fmt.Errorf("URL %q не принадлежит бакету %s", url, c.publicBase)
	}
	return strings.TrimPrefix(url, c.publicBase+"/"), nil
}

func (c *Client) PublicURL(key string) string {
	return c.publicBase + "/" + key
}

// Download качает объект в локальный файл.
//
// Идём через GetObject с ключами, а не обычным HTTP GET по публичному URL,
// хотя бакет и public-read: приватность бакета — вопрос настройки, которая
// может измениться, а воркеру всё равно нужны креды для загрузки результата.
func (c *Client) Download(ctx context.Context, url, destPath string) (int64, error) {
	key, err := c.KeyFromURL(url)
	if err != nil {
		return 0, err
	}

	f, err := os.Create(destPath)
	if err != nil {
		return 0, fmt.Errorf("не удалось создать %s: %w", destPath, err)
	}
	defer f.Close()

	n, err := c.downloader.Download(ctx, f, &s3.GetObjectInput{
		Bucket: aws.String(c.bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		return 0, fmt.Errorf("не удалось скачать %s: %w", key, err)
	}
	return n, nil
}

// Upload заливает один локальный файл под заданным ключом.
func (c *Client) Upload(ctx context.Context, localPath, key string) error {
	f, err := os.Open(localPath)
	if err != nil {
		return fmt.Errorf("не удалось открыть %s: %w", localPath, err)
	}
	defer f.Close()

	_, err = c.uploader.Upload(ctx, &s3.PutObjectInput{
		Bucket:       aws.String(c.bucket),
		Key:          aws.String(key),
		Body:         f,
		ContentType:  aws.String(ContentType(localPath)),
		CacheControl: aws.String(CacheControl(localPath)),
	})
	if err != nil {
		return fmt.Errorf("не удалось залить %s: %w", key, err)
	}
	return nil
}

// Object — локальный файл и ключ, под которым он должен оказаться в бакете.
type Object struct {
	LocalPath string
	Key       string
}

// UploadMany заливает набор объектов, держа в полёте не больше concurrency
// запросов, и возвращает первую ошибку.
//
// Заливка сегментов — это сотня запросов, каждый из которых почти целиком
// ожидание сети: TLS-хендшейк, отправка, ответ. Последовательно это заметная
// доля всего времени задачи при том, что ни CPU, ни канал не заняты. Ошибка
// отменяет остальные: смысла дозаливать набор, который всё равно не будет
// объявлен master-плейлистом, нет — повтор задачи перезальёт всё заново по тем
// же детерминированным ключам.
func (c *Client) UploadMany(ctx context.Context, objects []Object, concurrency int) error {
	if len(objects) == 0 {
		return nil
	}
	if concurrency < 1 {
		concurrency = 1
	}
	if concurrency > len(objects) {
		concurrency = len(objects)
	}

	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	queue := make(chan Object)
	errs := make(chan error, concurrency)

	var wg sync.WaitGroup
	for i := 0; i < concurrency; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for obj := range queue {
				if err := c.Upload(ctx, obj.LocalPath, obj.Key); err != nil {
					errs <- err
					cancel()
					return
				}
			}
		}()
	}

send:
	for _, obj := range objects {
		select {
		case queue <- obj:
		case <-ctx.Done():
			break send
		}
	}
	close(queue)
	wg.Wait()
	close(errs)

	// Первая ошибка — содержательная; остальные, скорее всего, context.Canceled
	// от нашей же отмены.
	if err := <-errs; err != nil {
		return err
	}
	return ctx.Err()
}

// ContentType — по расширению. Для .m3u8 и .ts угадывание по содержимому
// (что сделал бы SDK сам) даёт application/octet-stream, на котором часть
// плееров отказывается играть HLS.
func ContentType(name string) string {
	switch strings.ToLower(path.Ext(name)) {
	case ".m3u8":
		return "application/vnd.apple.mpegurl"
	case ".ts":
		return "video/mp2t"
	case ".m4s", ".mp4":
		return "video/mp4"
	case ".webp":
		return "image/webp"
	default:
		return "application/octet-stream"
	}
}

// CacheControl: сегменты неизменны по смыслу — их содержимое привязано к
// конкретной нарезке и переписывается только при полном ре-транскоде.
// Плейлисты и постер живут меньше именно поэтому: если видео когда-нибудь
// перетранскодируют (другая лестница, другой постер), клиенты подхватят
// изменение за сутки, а не будут годами держать ссылки на старые сегменты.
func CacheControl(name string) string {
	switch strings.ToLower(path.Ext(name)) {
	case ".m3u8":
		return "public, max-age=3600"
	case ".webp":
		return "public, max-age=86400"
	default:
		return "public, max-age=31536000, immutable"
	}
}
