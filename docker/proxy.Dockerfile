FROM nginx
RUN rm /etc/nginx/conf.d/default.conf
COPY config/nginx.conf /etc/nginx/nginx.conf
# Networks of the reverse proxies in front of this one, whose X-Forwarded-For is trusted
# (space-separated CIDRs, e.g. "10.0.0.0/24"); empty = only Docker's default networks.
ARG TRUSTED_PROXY_CIDRS=""
RUN for cidr in $TRUSTED_PROXY_CIDRS; do echo "set_real_ip_from $cidr;"; done > /etc/nginx/trusted_proxies.conf
