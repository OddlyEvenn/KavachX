import axios from 'axios';

// Points to the ML service (/v2/predict when ML_API_VERSION=v2, or legacy /predict)
const ML_API_VERSION = process.env.ML_API_VERSION || 'v1';
const ML_API_URL = process.env.ML_API_URL || (ML_API_VERSION === 'v2' ? 'http://localhost:8000/v2/predict' : 'http://localhost:5000/predict');

/**
 * Sends all 36 raw features to the ML service and returns the parsed response.
 * All severity/categorization is determined exclusively by the ML model.
 * No hardcoded overrides are applied.
 *
 * @param {string} sector - The sector of the event (e.g., 'HEALTHCARE').
 * @param {object} metrics - An object containing the 36 raw feature values.
 * @returns {object} - Parsed ML response with attack_detected, severity_score, etc.
 */
const V2_NETWORK_KEYS = [
    'flow_duration', 'header_length', 'protocol_type', 'rate', 'srate', 'drate',
    'fin_flag_number', 'syn_flag_number', 'rst_flag_number', 'psh_flag_number', 'ack_flag_number',
    'syn_count', 'ack_count', 'fin_count', 'rst_count', 'tot_sum',
    'min_pkt_len', 'max_pkt_len', 'avg_pkt_len', 'std_pkt_len', 'iat', 'number_packets',
    'tcp', 'udp', 'icmp', 'http', 'https', 'dns', 'ssh', 'arp',
];

function toV2NetworkPayload(metrics) {
    if (metrics && metrics.flow_duration !== undefined) {
        const clean = {};
        for (const k of V2_NETWORK_KEYS) {
            clean[k] = Number(metrics[k] ?? 0);
        }
        return clean;
    }
    const pktCount = Number(metrics?.packet_count ?? 50);
    const byteCount = Number(metrics?.byte_count ?? 5000);
    const pps = Number(metrics?.packets_per_second ?? 1);
    const synCount = Number(metrics?.syn_packet_count ?? 5);
    const synAck = Number(metrics?.syn_ack_ratio ?? 0.8);
    const avgPkt = byteCount / Math.max(pktCount, 1);

    return {
        flow_duration: 1.0,
        header_length: 20.0,
        protocol_type: 6.0,
        rate: pps,
        srate: pps,
        drate: 0.0,
        fin_flag_number: 0.0,
        syn_flag_number: synCount > 10 ? 1.0 : 0.0,
        rst_flag_number: 0.0,
        psh_flag_number: 0.0,
        ack_flag_number: synAck > 0.5 ? 1.0 : 0.0,
        syn_count: synCount,
        ack_count: Math.round(synCount * synAck),
        fin_count: 0.0,
        rst_count: 0.0,
        tot_sum: byteCount,
        min_pkt_len: 64.0,
        max_pkt_len: Math.max(64.0, Math.min(1500.0, avgPkt)),
        avg_pkt_len: Math.max(64.0, avgPkt),
        std_pkt_len: 0.0,
        iat: 1.0 / Math.max(pps, 1),
        number_packets: pktCount,
        tcp: 1.0,
        udp: 0.0,
        icmp: 0.0,
        http: Number(metrics?.api_request_count ?? 0) > 0 ? 1.0 : 0.0,
        https: 0.0,
        dns: 0.0,
        ssh: 0.0,
        arp: Number(metrics?.arp_request_rate ?? 0) > 5 ? 1.0 : 0.0,
    };
}

export const analyzeMetrics = async (sector, metrics) => {
    try {
        // Build the 36-feature payload or V2 30-feature network payload.
        const isV2 = ML_API_VERSION === 'v2' || ML_API_URL.includes('/v2/');
        const payload = isV2 ? toV2NetworkPayload(metrics) : {
            // --- Network Traffic Features ---
            packet_count:               metrics.packet_count               ?? 50,
            byte_count:                 metrics.byte_count                 ?? 5000,
            syn_packet_count:           metrics.syn_packet_count           ?? 5,
            syn_ack_ratio:              metrics.syn_ack_ratio              ?? 0.8,
            unique_source_ips:          metrics.unique_source_ips          ?? 2,
            unique_destination_ips:     metrics.unique_destination_ips     ?? 2,
            packets_per_second:         metrics.packets_per_second         ?? 1,

            // --- Authentication Features ---
            failed_login_count:         metrics.failed_login_count         ?? 0,
            login_attempts:             metrics.login_attempts             ?? 1,

            // --- SSL / TLS Features ---
            ssl_certificate_valid:      metrics.ssl_certificate_valid      ?? 1,
            certificate_mismatch:       metrics.certificate_mismatch       ?? 0,

            // --- ARP / Network Scanning Features ---
            arp_request_rate:           metrics.arp_request_rate           ?? 2,
            mac_change_rate:            metrics.mac_change_rate            ?? 0,
            duplicate_ip_detected:      metrics.duplicate_ip_detected      ?? 0,

            // --- Phishing / Web Features ---
            url_length:                 metrics.url_length                 ?? 25,
            suspicious_keyword_count:   metrics.suspicious_keyword_count   ?? 0,
            domain_age:                 metrics.domain_age                 ?? 1000,
            redirect_count:             metrics.redirect_count             ?? 0,

            // --- File System / Ransomware Features ---
            file_modification_rate:     metrics.file_modification_rate     ?? 5,
            file_rename_count:          metrics.file_rename_count          ?? 1,
            file_extension_change:      metrics.file_extension_change      ?? 0,
            registry_modification_rate: metrics.registry_modification_rate ?? 1,

            // --- System Performance Features ---
            cpu_usage_spike:            metrics.cpu_usage_spike            ?? 10,
            disk_write_rate:            metrics.disk_write_rate            ?? 20,

            // --- API / HTTP Features ---
            api_request_count:          metrics.api_request_count          ?? 5,
            http_response_code_200:     metrics.http_response_code_200     ?? 100,
            http_response_code_404:     metrics.http_response_code_404     ?? 0,
            user_agent_missing:         metrics.user_agent_missing         ?? 0,
            referrer_missing:           metrics.referrer_missing           ?? 0,

            // --- Session Features ---
            cookie_count:               metrics.cookie_count               ?? 5,
            session_duration:           metrics.session_duration           ?? 1200,

            // --- System Resource Features ---
            process_count:              metrics.process_count              ?? 40,
            thread_count:               metrics.thread_count               ?? 100,
            memory_usage_mb:            metrics.memory_usage_mb            ?? 2048,
            network_io_rate:            metrics.network_io_rate            ?? 50,
            system_up_time:             metrics.system_up_time             ?? 7200,
        };

        const response = await axios.post(ML_API_URL, payload, { timeout: 8000 });
        const data = response.data;

        // --- Parse the ML response directly. No hardcoded overrides. ---
        // Expected fields from ML/expected_output.json:
        //   attack_detected, anomaly_score, attack_type, attack_category,
        //   confidence_score, false_positive_prob, severity_score, risk_score, recommended_action

        const attackType = data.attack_type || 'Normal';
        const isAnomaly = data.attack_detected === true;
        // Respect the ML model's explicit severity_score if the type is not Normal.
        const severity = attackType !== 'Normal' && data.severity_score
            ? data.severity_score.toLowerCase()
            : null; // null severity for normal traffic

        return {
            model_version:       data.model_version        || (isV2 ? '2.0.0' : '1.1.0'),
            runtime:             data.runtime              || (isV2 ? 'onnx' : 'flask-legacy'),
            is_anomaly:          isAnomaly,
            attack_detected:     isAnomaly,
            anomaly_score:       parseFloat(data.attack_probability ?? data.anomaly_score ?? 0),
            confidence:          parseFloat(data.confidence_score ?? 0),
            attack_type:         attackType,
            attack_category:     data.attack_category      || attackType,
            false_positive_prob: parseFloat(data.false_positive_prob ?? 0),
            severity:            severity,               // Raw from ML: 'High', 'Medium', 'Low', or null
            risk_score:          parseFloat(data.risk_score ?? 0),
            recommended_action:  data.recommended_action  || 'Monitor',
            explanation:         `Model: ${data.model_version || (isV2 ? '2.0.0' : '1.1.0')} | Attack: ${attackType} | Severity: ${data.severity_score || 'N/A'} | Risk: ${data.risk_score ?? 0} | Action: ${data.recommended_action || 'Monitor'}`
        };

    } catch (error) {
        const status = error.response?.status;
        const errorDetail = error.response?.data?.error || error.message;
        const isSchemaMismatch = status === 422 || status === 400;
        console.error(`[ML Client] Analysis Error (${status || 'network'}): ${errorDetail}`);
        // Do NOT pretend the old model is accurate or fabricate a threat alert.
        // Return an explicit degraded/unavailable state with null severity.
        return {
            is_anomaly:          false,
            attack_detected:     false,
            degraded:            true,
            anomaly_score:       0,
            confidence:          0.0,
            attack_type:         isSchemaMismatch ? 'ML_DEGRADED_SCHEMA' : 'ML_UNAVAILABLE',
            attack_category:     'System Degraded',
            false_positive_prob: 0,
            severity:            null,
            risk_score:          0,
            recommended_action:  'Check ML Service',
            explanation:         `ML Analysis degraded: ${errorDetail}`
        };
    }
};
