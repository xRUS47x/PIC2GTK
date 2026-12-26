/* Double precision only. Keep Python reference evaluation order. */
#include <math.h>
#include <stddef.h>

void composite(size_t n, const double *c, const double *mask, double *out, int solid) {
    for (size_t i=0; i<n; i++,out+=4) {
        const double *p=c+(solid?0:i*4);
        double a=p[3]*mask[i], t=1.-a;
        for (int k=0;k<3;k++) out[k]=(p[k]*p[3])*mask[i]+t*out[k];
        out[3]=a+t*out[3];
    }
}

void stack(size_t n,const double *top,double *out) {
    for (size_t i=0;i<n;i++,out+=4,top+=4) {
        double t=1.-top[3];
        for (int k=0;k<4;k++) out[k]=top[k]+t*out[k];
    }
}

typedef struct { double d,delta,norm,den; } Axis;
static Axis term(double v,double lo,double hi,double r) {
    double delta=fmax(fmax(lo+r-v,v-(hi-r)),0.);
    return (Axis){fmin(v-lo,hi-v),delta,delta/r,delta/(r*r)};
}
void rounded(int w,int h,int s,double l,double t,double r,double b,double rx,double ry,double *out) {
    Axis xs[1024];
    for(int j=0;j<s;j++) for(int i=0;i<s;i++) {
        for(int x=0;x<w;x++) xs[x]=term((x+.5)+(i+.5)/s-.5,l,r,rx);
        for(int y=0;y<h;y++) {
            Axis v=term((y+.5)+(j+.5)/s-.5,t,b,ry);
            double *row=out+y*w;
            for(int x=0;x<w;x++) {
                Axis u=xs[x];
                double d=u.d<v.d?u.d:v.d;
                if(d<=-.5/s) continue;
                if(u.delta>0 && v.delta>0) {
                    double q=hypot(u.norm,v.norm),den=hypot(u.den,v.den);
                    double e=(1.-q)*(den>1e-12?q/den:fmin(rx,ry));
                    if(e<d)d=e;
                }
                double f=.5+d*s;
                row[x]+=f<0?0:f>1?1:f;
            }
        }
    }
}

/* Fuse masking and source-over derivatives without a gathered H*W*4*K copy.
   RGB rows precede all alpha anchors, exactly as in the reference objective. */
int project_overlay(size_t pixels, size_t columns, size_t valid, size_t anchors,
                    const unsigned char *mask, const double *input, const double *bg,
                    const double *observed, const double *alpha, double *out) {
    size_t v=0, a=0;
    for (size_t i=0;i<pixels;i++) {
        if (!mask[i]) continue;
        if (v>=valid) return 0;
        const double *p=input+i*4*columns;
        if (observed) {
            for (size_t k=0;k<3;k++)
                out[3*v+k]=p[k]+(1.-p[3])*bg[3*v+k]-observed[3*v+k];
        } else {
            for (size_t k=0;k<3;k++)
                for (size_t j=0;j<columns;j++)
                    out[(3*v+k)*columns+j]=p[k*columns+j]-bg[3*v+k]*p[3*columns+j];
        }
        v++;
        if (mask[i]==2) {
            if (a>=anchors) return 0;
            if (observed) out[3*valid+a]=.25*(p[3]-alpha[a]);
            else for (size_t j=0;j<columns;j++)
                out[(3*valid+a)*columns+j]=.25*p[3*columns+j];
            a++;
        }
    }
    return v==valid && a==anchors;
}

/* J starts at zero. Each stop only contributes its RGB diagonal and alpha column. */
void color_derivative(size_t count,size_t n,const double *q,const double *colors,
                      const double *below,double *jac,int solid) {
    for (size_t i=0;i<count;i++) {
        const double *c=colors+(solid?0:i*4);
        for (size_t k=0;k<n;k++) {
            double weight=q[k*count+i];
            double *row=jac+(i*4*n+k)*4;
            for (size_t ch=0;ch<3;ch++) {
                row[4*n*ch+ch]=weight*c[3];
                row[4*n*ch+3]=weight*(c[ch]-below[i*4+ch]);
            }
            row[12*n+3]=weight*(1.-below[i*4+3]);
        }
    }
}

/* Write one central-difference column directly into the observation space.
   Keep the same subtract/divide/project order as the dense reference. */
int overlay_column(size_t pixels, size_t columns, size_t col,
                   size_t valid, size_t anchors, double step,
                   const unsigned char *mask, const double *bg,
                   const double *right, const double *left, double *out) {
    if (col >= columns || !(step > 0.)) return 0;
    size_t v=0, a=0;
    for (size_t i=0; i<pixels; ++i) {
        if (!mask[i]) continue;
        if (v>=valid) return 0;
        size_t offset=4*i;
        double da=(right[offset+3]-left[offset+3])/step;
        for (size_t k=0; k<3; ++k) {
            double dc=(right[offset+k]-left[offset+k])/step;
            out[(3*v+k)*columns+col]=dc-bg[3*v+k]*da;
        }
        ++v;
        if (mask[i]==2) {
            if (a>=anchors) return 0;
            out[(3*valid+a)*columns+col]=.25*da;
            ++a;
        }
    }
    return v==valid && a==anchors;
}

/* Integer-only fast path. Defer every rejection and mismatch to the
   reference checks so the diagnostic distinction is preserved. */
int exact_pair(size_t pixels, const unsigned char *a, const unsigned char *b) {
    unsigned int bad=0;
    for(size_t i=0;i<pixels;++i,a+=4,b+=4) {
        bad |= (a[0]^b[0]) | (a[1]^b[1]) | (a[2]^b[2]) | (a[3]^b[3]);
        bad |= (a[0]>a[3]) | (a[1]>a[3]) | (a[2]>a[3]);
    }
    return bad==0;
}

/* Contiguous Cairo ARGB32 input owns its memory until the caller returns. */
void rgba_copy(size_t n, const unsigned char *restrict in, unsigned char *restrict out) {
    for (size_t i=0;i<n;i++,in+=4,out+=4) {
#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
        out[0]=in[2];out[1]=in[1];out[2]=in[0];out[3]=in[3];
#else
        out[0]=in[1];out[1]=in[2];out[2]=in[3];out[3]=in[0];
#endif
    }
}
