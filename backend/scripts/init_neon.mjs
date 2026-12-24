import 'dotenv/config';
import fs from 'fs';
import bcrypt from 'bcryptjs';
import pg from 'pg';

const pool = new pg.Pool({ connectionString: process.env.DATABASE_URI });

try {
  for (const file of [
    'migrations/000_base_schema.sql',
    'migrations/001_phase0_security_hardening.sql',
    'migrations/002_phase4_reliability.sql',
  ]) {
    const sql = fs.readFileSync(file, 'utf8');
    await pool.query(sql);
    console.log('Applied:', file);
  }

  const adminEmail = process.env.SEED_ADMIN_EMAIL || 'pateleven8@gmail.com';
  const adminPass = process.env.SEED_ADMIN_PASSWORD || 'pateleven8@1234';
  const adminName = process.env.SEED_ADMIN_NAME || 'Even Patel';
  const hash = await bcrypt.hash(adminPass, 10);

  await pool.query(
    `INSERT INTO users (email, password, role, name, sector, is_active, is_verified)
     VALUES ($1, $2, 'ADMIN', $3, NULL, TRUE, TRUE)
     ON CONFLICT (email) DO UPDATE
       SET password = EXCLUDED.password,
           role = 'ADMIN',
           name = EXCLUDED.name,
           is_active = TRUE,
           is_verified = TRUE`,
    [adminEmail, hash, adminName]
  );

  const res = await pool.query(
    'SELECT email, role, name, is_active, is_verified FROM users WHERE email = $1',
    [adminEmail]
  );
  console.log('ADMIN_READY:', res.rows[0]);
} finally {
  await pool.end();
}
