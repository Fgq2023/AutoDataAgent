"""Read raw development sources. No join results, derived labels or statistics on disk."""
from pathlib import Path
import gzip, hashlib, io, json, shutil, tarfile, time, zipfile

RAW = {
 'taxi.parquet':'c4d59da7bbc8abaeeeb1727947ee93d9891a71acb42854bd80db1571b2030510',
 'zones.csv':'1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed',
 'flights.tgz':'d9ef2f5cf1bebca7e30b4daf69dcd7a8fd71f25b7196f5dc489879ad7e3e8a37'
}
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def unpack(raw):
    start=time.perf_counter_ns()
    for f, expected in RAW.items():
        if sha(raw/f)!=expected:
            raise ValueError('source mismatch '+f)
    base=raw/'air'
    base.mkdir()
    prefix='nycflights13-0.0.3/nycflights13/data/'
    with tarfile.open(raw/'flights.tgz','r:gz') as z:
        for name in ('airlines','airports','weather','planes'):
            (base/f'{name}.csv').write_bytes(z.extractfile(prefix+name+'.csv').read())
        with zipfile.ZipFile(io.BytesIO(z.extractfile(prefix+'flights.csv.zip').read())) as arc:
            with arc.open('flights.csv') as f, (base/'flights.csv.gz').open('wb') as sink:
                with gzip.GzipFile(fileobj=sink,mode='wb',mtime=0,compresslevel=5) as dest:
                    shutil.copyfileobj(f,dest)
    (base/'setup.json').write_text(json.dumps(dict(archive_to_files_ns=time.perf_counter_ns()-start,
        sha={p.name:sha(p) for p in base.iterdir()}),indent=2),encoding='utf8')


def files(root,fid):
    if fid.startswith('T'):
        return [root/'taxi.parquet',root/'zones.csv']
    if fid.startswith('F'):
        return [root/'air'/f for f in ('flights.csv.gz','airlines.csv','airports.csv','planes.csv','weather.csv')]
    if fid.startswith('S'):
        folder=root/'star'
        return [folder/f'part{i}.parquet' for i in range(int(fid[1]))]+[
            folder/('customers.csv.gz' if fid[2]=='G' else 'customers.parquet'),
            folder/'products.parquet', folder/'stores.parquet']
    raise ValueError(fid)


def rel(path, numeric=False):
    p=path.as_posix().replace("'","''")
    if p.endswith('.parquet'):
        return f"read_parquet('{p}')"
    opts="header=true,auto_detect=false,delim=',',quote='\"',escape='\"'"
    if numeric:
        cols="{'cid':'INTEGER','region':'INTEGER','email':'VARCHAR','shipping_address':'VARCHAR'}"
        return f"read_csv('{p}',{opts},columns={cols})"
    if p.endswith('zones.csv'):
        cols="{'LocationID':'INTEGER','Borough':'VARCHAR','Zone':'VARCHAR','service_zone':'VARCHAR'}"
        return f"read_csv('{p}',{opts},columns={cols})"
    with (gzip.open(path,'rt',encoding='utf8') if p.endswith('.gz') else path.open(encoding='utf8')) as f:
        header=f.readline().strip().split(',')
    if not header or not all(col.replace('_','').isalnum() for col in header):
        raise ValueError(header)
    cols='{'+','.join("'"+name+"':'VARCHAR'" for name in header)+'}'
    return f"read_csv('{p}',{opts},columns={cols},nullstr=['NA',''])"


def plan(paths,fid):
    """Return key fields and relational projection, never a prejoined cache."""
    if fid[0]=='T':
        fact,areas=map(rel,paths)
        zone='Borough' if fid=='T1' else 'service_zone'
        x=("date_diff('second',tpep_pickup_datetime,tpep_dropoff_datetime)" if fid=='T1'
           else 'floor(fare_amount)::BIGINT')
        return 'a,b',f"""WITH areas AS MATERIALIZED (SELECT LocationID,{zone} FROM {areas})
          SELECT pu.{zone} AS a, dest.{zone} AS b, {x} AS x FROM {fact} trips
          JOIN areas pu ON pu.LocationID=trips.PULocationID
          JOIN areas dest ON dest.LocationID=trips.DOLocationID WHERE {x}>=0"""
    if fid[0]=='F':
        f,airlines,airports,planes,weather=map(rel,paths)
        delay='arr_delay' if fid=='F1' else 'dep_delay'
        return 'a,b,c,d',f"""SELECT al.name AS a, ap.tzone AS b,
            IF(pl.seats::INT<=100,'S','L') AS c, IF(w.visib::DOUBLE<10,'poor','clear') AS d,
            f.{delay}::INTEGER AS x
            FROM {f} f
            JOIN {airlines} al ON al.carrier=f.carrier
            JOIN {airports} ap ON f.dest=ap.faa
            JOIN {planes} pl ON f.tailnum=pl.tailnum
            JOIN {weather} w ON w.origin=f.origin AND w.time_hour=f.time_hour
            WHERE al.name IS NOT NULL AND ap.tzone IS NOT NULL AND pl.seats IS NOT NULL
            AND w.visib IS NOT NULL AND f.{delay} IS NOT NULL"""
    fact='read_parquet(['+','.join("'"+p.as_posix().replace("'","''")+"'" for p in paths[:-3])+'])'
    cust,prod,store=rel(paths[-3],True),rel(paths[-2]),rel(paths[-1])
    return 'a,b,c',f"""SELECT cu.region a, p.category b, s.channel c, f.delay x FROM {fact} f
              JOIN {cust} cu USING(cid) JOIN {prod} p USING(pid) JOIN {store} s USING(sid)"""


if __name__=='__main__':
    import sys
    unpack(Path(sys.argv[1]).resolve())
