"""Mathematical contracts only. Z3 proves each implication by refuting its negation."""
import unittest
import z3 as z


class Proofs(unittest.TestCase):
    def prove(self, assumptions, claim):
        s = z.Solver()
        s.add(*assumptions)
        self.assertEqual(s.check(), z.sat, s.sexpr())
        s.add(z.Not(claim))
        self.assertEqual(s.check(), z.unsat, s.sexpr())

    def test_strict_majority_is_unique(self):
        a,b,rest = z.Ints('a b rest')
        total = a+b+rest
        self.prove([a>=0,b>=0,rest>=0,a>=3,2*a>total],2*b<=total)

    def test_fragmentation_preserves_decision(self):
        a,x,y,rest = z.Ints('contact part1 part2 rest')
        choose = lambda n: z.And(n>=3,2*n>n+rest)
        self.prove([x>=0,y>=0,rest>=0,a==x+y],choose(a)==choose(y+x))

    def test_edge_keys_are_injective_for_uint16(self):
        i,j,u,v = z.Ints('i j u v')
        self.prove([0<i,i<j,j<65536,0<u,u<v,v<65536,65536*i+j==65536*u+v],
                   z.And(i==u,j==v))

    def test_shadow_shift_union_induction(self):
        # Extend by d<=length. No missing shift or extra shift can be generated.
        k,n,d = z.Ints('k n d')
        in_union = z.Or(z.And(0<=k,k<n), z.And(d<=k,k<d+n))
        self.prove([n>=1,1<=d,d<=n],in_union==z.And(0<=k,k<n+d))

    def test_clipping_preserves_grid_edges(self):
        x,y,u,v,l,t,r,b = z.Ints('x y u v l t r b')
        neighbor = lambda a,c,d,e: z.Abs(a-d)+z.Abs(c-e)==1
        self.prove([l<=x,x<r,l<=u,u<r,t<=y,y<b,t<=v,v<b],
                   z.And(x-l>=0,y-t>=0,x-l<r-l,y-t<b-t,
                         neighbor(x,y,u,v)==neighbor(x-l,y-t,u-l,v-t)))

    def test_seed_round_trip_with_two_decimal_quantization(self):
        # Seed at centre of a pixel, nearest-cent rounding error <= 0.005.
        # Exact real arithmetic. 600 / analysis_dpi must be greater than 0.01.
        p = z.Int('pixel')
        scale,seed = z.Reals('scale seed')
        centre = (p+z.RealVal('0.5'))*scale
        self.prove([p>=0,scale>z.RealVal('0.01'), z.Abs(centre-seed)<=z.RealVal('0.005')],
                   z.And(p*scale<seed,seed<(p+1)*scale))

    def test_paving_aggregation_additivity(self):
        # The old score is mean(255-gray) + 80*mean(gray<238).
        n,m,a,b,i,j = z.Ints('n m sumGrayA sumGrayB coveredA coveredB')
        self.prove([n>0,m>0,a>=0,b>=0,i>=0,j>=0],
                   255*(n+m)-(a+b)+80*(i+j)==(255*n-a+80*i)+(255*m-b+80*j))

    def test_erase_cannot_enter_protected_or_unselected_areas(self):
        zone,allowed,protected = z.Bools('zone allowed protected')
        erase = z.And(zone,allowed,z.Not(protected))
        self.prove([z.Or(protected,z.Not(zone),z.Not(allowed))],z.Not(erase))

    def test_two_shades_cannot_alternate_on_triangle(self):
        # Each pair shares a boundary. At least one adjacent pair must coincide.
        a,b,c = z.Bools('a b c')
        self.prove([],z.Or(a==b,b==c,c==a))


if __name__=='__main__':
    unittest.main()
