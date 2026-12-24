import os from 'os';
import pool from '../utils/db.js';
import redisClient from '../utils/redisClient.js';
import { EVENTS_DLQ_STREAM, EVENTS_STREAM } from '../services/ingestionQueue.service.js';

export const getSystemMetrics = async (req, res) => {
    try {
        const loadAvg = os.loadavg();
        const cpuUsage = os.cpus().length > 0
            ? Math.min(Math.round((loadAvg[0] / os.cpus().length) * 100), 100)
            : 0;

        const totalMem = os.totalmem();
        const freeMem = os.freemem();
        const usedMem = totalMem - freeMem;
        const procMem = process.memoryUsage();

        let requestCount = 0;
        let streamBacklog = 0;
        let dlqLength = 0;

        if (redisClient?.isOpen) {
            const hour = new Date().getHours();
            requestCount = Number((await redisClient.get(`metrics:requests:${hour}`)) || 0);
            streamBacklog = await redisClient.xLen(EVENTS_STREAM).catch(() => 0);
            dlqLength = await redisClient.xLen(EVENTS_DLQ_STREAM).catch(() => 0);
        }

        const dbPool = {
            totalCount: pool.totalCount ?? 0,
            idleCount: pool.idleCount ?? 0,
            waitingCount: pool.waitingCount ?? 0,
        };

        const metrics = {
            cpu: { current: cpuUsage, label: `${cpuUsage}%` },
            memory: {
                used: (usedMem / (1024 ** 3)).toFixed(1),
                total: (totalMem / (1024 ** 3)).toFixed(0),
                rssMb: Math.round(procMem.rss / (1024 ** 2)),
                label: `${(usedMem / (1024 ** 3)).toFixed(1)}GB / ${(totalMem / (1024 ** 3)).toFixed(0)}GB`,
            },
            network: { requests: requestCount, label: `${requestCount} Req/hr` },
            queue: {
                streamBacklog,
                dlqLength,
                redisConnected: Boolean(redisClient?.isOpen),
            },
            dbPool,
        };

        res.json({ metrics, history: [] });
    } catch (error) {
        res.status(500).json({ message: 'Error fetching metrics', error: error.message });
    }
};
