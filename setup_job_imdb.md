# Setup guide: JOB queries + IMDb database on PostgreSQL (macOS)

_Created: 3 Dec 2026. Uses PostgreSQL 18.6. Checked against both repositories' READMEs on 3 Dec 2026._

**Goal:** a PostgreSQL database called `imdb` with the IMDb data used in the JOB paper, plus the 113 JOB queries, so you can run `EXPLAIN ANALYZE` on them.

**Your machine (checked):** Homebrew, Docker and PostgreSQL 18.6 are installed. About 45 GB of disk is free, and you need about 15 GB for this (download, CSVs, database, indexes). 18 GB RAM is fine.

**Time:** about 1 to 2 hours, mostly waiting for the download and the load.

**Quick way (scripts, added 24 Dec 2026):** the steps below are now scripted. From `aiml589_project/`:

```sh
scripts/download_job.sh      # Step 2: JOB queries -> data/join_order_benchmark/
scripts/download_imdb.sh     # Step 3: IMDb CSVs  -> ~/Developer/Workspace/job_data/csv
scripts/setup_db.sh          # Steps 4 to 6: database, load, indexes, VACUUM ANALYZE
```

The rest of this guide explains each step.

---

## Step 0. Folder layout

Keep the data **outside** any Git repository (it is several GB).

```sh
mkdir -p ~/job_data/csv          # IMDb CSV files
cd ~/Developer/Workspace/vuw_ai/research_project/aiml589_project
```

---

## Step 1. PostgreSQL (done)

**Installed: PostgreSQL 18.6** (Homebrew, `/opt/homebrew/opt/postgresql@18`). The service is running and accepting connections (checked 3 Dec 2026).

The `bin` folder is **not on your PATH** yet, so `psql` is not found. Add it:

```sh
echo 'export PATH="/opt/homebrew/opt/postgresql@18/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
psql --version                   # PostgreSQL 18.6
```

Record "PostgreSQL 18.6" in your research log. Check with Dr Ma that version 18 is fine. (pg_hint_plan must support version 18; check this before Step 9.)

---

## Step 2. Download the JOB queries

```sh
git clone https://github.com/gregrahn/join-order-benchmark.git
ls join-order-benchmark | head
```

You should see `1a.sql ... 33c.sql` (113 queries), plus:
- `schema.sql`: creates the 21 IMDb tables
- `fkindexes.sql`: indexes on the foreign key columns

---

## Step 3. Download the IMDb data (from the JOB authors)

These are the **May 2013 CSV files used in the original paper**. The JOB README warns that the queries may give unexpected results on other versions of the data, so use this one.

```sh
cd ~/job_data
curl -L -o imdb.tgz http://event.cwi.nl/da/job/imdb.tgz      # about 1.2 GB
tar -xzf imdb.tgz -C csv
ls csv                                                      # 21 .csv files
```

---

## Step 4. Create the database and tables

```sh
createdb imdb
psql -d imdb -f ~/Developer/Workspace/vuw_ai/research_project/aiml589_project/join-order-benchmark/schema.sql
psql -d imdb -c '\dt'            # should list 21 tables
```

---

## Step 5. Load the CSV files

The files use a backslash (`\`) as the escape character, so the `escape '\'` option is needed.

Save this as `load_imdb.sh` in `aiml589_project/`:

```sh
#!/bin/zsh
CSV=~/job_data/csv
for t in aka_name aka_title cast_info char_name comp_cast_type company_name \
         company_type complete_cast info_type keyword kind_type link_type \
         movie_companies movie_info movie_info_idx movie_keyword movie_link \
         name person_info role_type title; do
  echo "Loading $t ..."
  psql -d imdb -c "\\copy $t from '$CSV/$t.csv' csv escape '\\'"
done
```

Run it:

```sh
chmod +x load_imdb.sh
./load_imdb.sh                   # takes 10 to 30 minutes
```

**If a table fails to load:** read the error line. The usual causes are a wrong path or a quoting problem. Fix it and load only that table again (run `TRUNCATE tablename;` first so no rows are duplicated).

---

## Step 6. Add indexes and statistics

```sh
psql -d imdb -f join-order-benchmark/fkindexes.sql    # foreign key indexes
psql -d imdb -c 'VACUUM ANALYZE;'                     # collect statistics (important!)
```

`ANALYZE` builds the statistics that PostgreSQL uses for its row estimates. Without it, all estimates are meaningless.

Note: Leis et al. tested both with and without foreign key indexes. Decide (with Dr Ma) which setup you use, and record it.

---

## Step 7. Check that it worked

Row counts (approximate values for this data set):

```sql
-- psql -d imdb
SELECT COUNT(*) FROM title;        -- about 2.5 million
SELECT COUNT(*) FROM cast_info;    -- about 36 million
SELECT COUNT(*) FROM movie_info;   -- about 15 million
```

Run a JOB query:

```sh
psql -d imdb -f join-order-benchmark/1a.sql
```

It should return one row with three columns.

---

## Step 8. First look at the optimiser

In `psql -d imdb`:

```sql
\timing on
\i join-order-benchmark/1a.sql                         -- run it

EXPLAIN ANALYZE                                         -- plan + real rows/time
SELECT MIN(mc.note) ... ;                               -- paste the body of 1a.sql
```

For each plan node, compare `rows=` (estimate) with `actual ... rows=` (true). Write down the biggest differences in your research log.

Then try forcing changes:

```sql
SET join_collapse_limit = 1;   -- join in the order written in FROM
SET enable_hashjoin = off;     -- forbid hash joins
SET geqo_threshold = 2;        -- force PostgreSQL's genetic optimiser
RESET ALL;                     -- back to defaults
```

---

## Step 9 (later). pg_hint_plan

You will need the **pg_hint_plan** extension to force your own join orders into PostgreSQL (for real run times). It is not in Homebrew, so you have to build it from source for your PostgreSQL version: https://github.com/ossc-db/pg_hint_plan. Do this after the baseline works. It is not needed for the C_out experiments.

---

## Extra: training workloads in imdb_pg_dataset

The repo https://github.com/RyanMarcus/imdb_pg_dataset also has more query sets on the same IMDb schema:
- `job_extended`: extra JOB-style queries (Neo paper)
- `ceb-imdb-3k`, `ceb-imdb-13k`: thousands of queries (CEB, from the Flow-Loss paper by Negi et al. 2021)

These could be useful **training data** for the learned cardinality estimator, so you do not train and test on the same JOB queries. The repo also links a ready-made PostgreSQL dump of the database (https://doi.org/10.7910/DVN/2QYZBT), as an alternative to Steps 3 to 6. Its Vagrant VM is not needed on a Mac with Homebrew.

**Citations:** if you use JOB, cite Leis et al. (2015). If you use the CEB or job_extended queries, the repo README lists which papers to cite.

---

## Checklist

- [x] PostgreSQL 18.6 installed and running
- [x] PostgreSQL `bin` added to PATH
- [x] JOB queries cloned (113 `.sql` files)
- [x] IMDb CSVs downloaded and loaded (21 tables)
- [x] `fkindexes.sql` applied, `VACUUM ANALYZE` done
- [x] Row counts look right
- [x] `1a.sql` runs
- [ ] `EXPLAIN ANALYZE` tried on 3 to 5 queries, notes in the research log
