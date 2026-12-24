# KavachX V2 Model Card — MULTICLASS

- **Artifact:** `champion_multiclass_calibrated.joblib` (`SHA-256: B7EEE3E920A6B044960521A4FD75E37250970FA4334FC5D20B65385BE3D5D7F4`)
- **Promoted:** `False`
- **Active Features (27):** `header_length, protocol_type, rate, fin_flag_number, syn_flag_number, rst_flag_number, psh_flag_number, ack_flag_number, syn_count, ack_count, fin_count, rst_count, tot_sum, min_pkt_len, max_pkt_len, avg_pkt_len, std_pkt_len, iat, number_packets, tcp, udp, icmp, http, https, dns, ssh, arp`
- **Test Rows:** `1604239`
- **Decision Threshold:** `0.5`
- **95% Bootstrap CI:** `{'mean': 0.406283, 'ci_low': 0.405941, 'ci_high': 0.406669}`
- **Promotion Checks:** `{'family_macro_f1': False}`
