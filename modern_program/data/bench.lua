-- Deterministic Lua workload for compiler-flag autotuning (adapted from the
-- Computer Language Benchmarks Game kernels; fixed sizes, no randomness, no I/O).
local N = tonumber(arg and arg[1]) or 1
local function fib(n) if n < 2 then return n end return fib(n-1) + fib(n-2) end
-- nbody
local PI, SOLAR_MASS, DPY = math.pi, 4*math.pi*math.pi, 365.24
local bodies = {
 {x=0,y=0,z=0,vx=0,vy=0,vz=0,mass=SOLAR_MASS},
 {x=4.84143144246472090e+00,y=-1.16032004402742839e+00,z=-1.03622044471123109e-01,vx=1.66007664274403694e-03*DPY,vy=7.69901118419740425e-03*DPY,vz=-6.90460016972063023e-05*DPY,mass=9.54791938424326609e-04*SOLAR_MASS},
 {x=8.34336671824457987e+00,y=4.12479856412430479e+00,z=-4.03523417114321381e-01,vx=-2.76742510726862411e-03*DPY,vy=4.99852801234917238e-03*DPY,vz=2.30417297573763929e-05*DPY,mass=2.85885980666130812e-04*SOLAR_MASS},
 {x=1.28943695621391310e+01,y=-1.51111514016986312e+01,z=-2.23307578892655734e-01,vx=2.96460137564761618e-03*DPY,vy=2.37847173959480950e-03*DPY,vz=-2.96589568540237556e-05*DPY,mass=4.36624404335156298e-05*SOLAR_MASS},
 {x=1.53796971148509165e+01,y=-2.59193146099879641e+01,z=1.79258772950371181e-01,vx=2.68067772490389322e-03*DPY,vy=1.62824170038242295e-03*DPY,vz=-9.51592254519715870e-05*DPY,mass=5.15138902046611451e-05*SOLAR_MASS},
}
local function advance(bodies, nbody, dt)
  for i=1,nbody do
    local bi = bodies[i]; local bix,biy,biz,bimass = bi.x,bi.y,bi.z,bi.mass; local bivx,bivy,bivz = bi.vx,bi.vy,bi.vz
    for j=i+1,nbody do
      local bj = bodies[j]; local dx,dy,dz = bix-bj.x, biy-bj.y, biz-bj.z
      local d2 = dx*dx+dy*dy+dz*dz; local mag = dt/(d2*math.sqrt(d2))
      local bm = bj.mass*mag; bivx=bivx-dx*bm; bivy=bivy-dy*bm; bivz=bivz-dz*bm
      bm = bimass*mag; bj.vx=bj.vx+dx*bm; bj.vy=bj.vy+dy*bm; bj.vz=bj.vz+dz*bm
    end
    bi.vx,bi.vy,bi.vz = bivx,bivy,bivz; bi.x=bix+dt*bivx; bi.y=biy+dt*bivy; bi.z=biz+dt*bivz
  end
end
local function energy(bodies, nbody)
  local e = 0
  for i=1,nbody do local bi=bodies[i]; local vx,vy,vz,bim = bi.vx,bi.vy,bi.vz,bi.mass; e = e + 0.5*bim*(vx*vx+vy*vy+vz*vz)
    for j=i+1,nbody do local bj=bodies[j]; local dx,dy,dz=bi.x-bj.x,bi.y-bj.y,bi.z-bj.z; e = e - bim*bj.mass/math.sqrt(dx*dx+dy*dy+dz*dz) end end
  return e
end
-- spectral norm
local function A(i,j) local ij=i+j-1; return 1.0/(ij*(ij-1)*0.5+i) end
local function Av(x,y,n) for i=1,n do local a=0; for j=1,n do a=a+x[j]*A(i,j) end y[i]=a end end
local function Atv(x,y,n) for i=1,n do local a=0; for j=1,n do a=a+x[j]*A(j,i) end y[i]=a end end
local function AtAv(x,y,t,n) Av(x,t,n); Atv(t,y,n) end
local function spectral(n) local u,v,t={},{},{}; for i=1,n do u[i]=1 end
  for i=1,10 do AtAv(u,v,t,n); AtAv(v,u,t,n) end
  local vBv,vv=0,0; for i=1,n do local ui,vi=u[i],v[i]; vBv=vBv+ui*vi; vv=vv+vi*vi end; return math.sqrt(vBv/vv) end
-- string / table work
local function strwork(n) local acc=0; local parts={}
  for i=1,n do parts[#parts+1]=string.format("%d:%x;", i, i*2654435761 % 4294967296) end
  local s=table.concat(parts); local cnt=0; for w in s:gmatch("%x+") do cnt=cnt+#w end
  local r=s:gsub("(%d+):", function(d) acc=acc+tonumber(d); return "" end); return acc+cnt+#r end
local function sortwork(n) local t={}; local x=12345
  for i=1,n do x=(x*1103515245+12345)%2147483648; t[i]=x end; table.sort(t); return t[1]+t[n]+t[n//2] end
local out = {}
for rep=1,N do
  out[#out+1]=fib(27)
  for i=1,200000 do advance(bodies,#bodies,0.01) end; out[#out+1]=string.format("%.9f",energy(bodies,#bodies))
  out[#out+1]=string.format("%.9f",spectral(400))
  out[#out+1]=strwork(120000)
  out[#out+1]=sortwork(300000)
end
print(table.concat(out," "))
