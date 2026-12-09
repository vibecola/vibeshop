package config

import (
	"math"
	"os"
	"runtime"
	"strconv"
	"strings"
)

// AvailableCPUs — сколько ядер реально отдано процессу.
//
// runtime.NumCPU() и /proc/cpuinfo, из которого считает ядра ffmpeg, показывают
// ядра ХОСТА и ничего не знают про `cpus:` в compose. На хосте с 4 ядрами и
// квотой в 2 это значит, что и x264, и рантайм Go планируют работу под вдвое
// большие ресурсы, чем получат: потоки дерутся за одну и ту же половину
// процессорного времени, а каждый лишний поток x264 — это ещё и свой буфер
// кадров, то есть память на ровном месте.
//
// Читаем квоту cgroup: сначала v2 (все современные системы), затем v1.
func AvailableCPUs() int {
	n := cgroupCPUQuota()
	if n <= 0 || n > runtime.NumCPU() {
		return runtime.NumCPU()
	}
	return n
}

// cgroupCPUQuota возвращает квоту в целых ядрах (вверх) или 0, если квоты нет.
func cgroupCPUQuota() int {
	// cgroup v2: одна строка "<quota> <period>", либо "max <period>".
	if data, err := os.ReadFile("/sys/fs/cgroup/cpu.max"); err == nil {
		fields := strings.Fields(string(data))
		if len(fields) == 2 {
			return cpusFromQuota(fields[0], fields[1])
		}
	}
	// cgroup v1: два файла, quota = -1 при отсутствии лимита.
	quota, qErr := os.ReadFile("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
	period, pErr := os.ReadFile("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
	if qErr == nil && pErr == nil {
		return cpusFromQuota(string(quota), string(period))
	}
	return 0
}

// cpusFromQuota — общий разбор для обеих версий cgroup.
//
// Округляем ВВЕРХ: при `cpus: 3.5` отдать три потока значит недоиспользовать
// полядра, а четыре — ровно попасть в квоту на всплеске. Недобор здесь дороже
// перебора, потому что перебор гасит планировщик, а недобор — не гасит никто.
func cpusFromQuota(quotaRaw, periodRaw string) int {
	quotaRaw = strings.TrimSpace(quotaRaw)
	if quotaRaw == "max" || quotaRaw == "-1" || quotaRaw == "" {
		return 0
	}
	quota, err := strconv.ParseFloat(quotaRaw, 64)
	if err != nil || quota <= 0 {
		return 0
	}
	period, err := strconv.ParseFloat(strings.TrimSpace(periodRaw), 64)
	if err != nil || period <= 0 {
		return 0
	}
	n := int(math.Ceil(quota / period))
	if n < 1 {
		return 1
	}
	return n
}
