# KavachX V2 Model Card — BINARY

- **Artifact:** `champion_binary_calibrated.joblib` (`SHA-256: 2E98F9253A3C87BCB0E6B169B54EF7F54C5032B7B4A6123803C2409470BD89C1`)
- **Promoted:** `False`
- **Active Features (27):** `header_length, protocol_type, rate, fin_flag_number, syn_flag_number, rst_flag_number, psh_flag_number, ack_flag_number, syn_count, ack_count, fin_count, rst_count, tot_sum, min_pkt_len, max_pkt_len, avg_pkt_len, std_pkt_len, iat, number_packets, tcp, udp, icmp, http, https, dns, ssh, arp`
- **Test Rows:** `1604239`
- **Decision Threshold:** `0.41`
- **95% Bootstrap CI:** `{'mean': 0.965983, 'ci_low': 0.965753, 'ci_high': 0.966201}`
- **Promotion Checks:** `{'binary_f1': True, 'attack_recall': False, 'benign_fpr': False, 'ece': True}`
