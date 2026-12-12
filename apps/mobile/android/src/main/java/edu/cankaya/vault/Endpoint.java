package edu.cankaya.vault;

import java.net.URI;

final class Endpoint {
    static URI health(String origin) {
        URI uri = URI.create(origin);
        if (!"https".equals(uri.getScheme()) || uri.getHost() == null ||
            uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null ||
            !("".equals(uri.getRawPath()) || "/".equals(uri.getRawPath()))) {
            throw new IllegalArgumentException("Expected HTTPS origin");
        }
        return uri.resolve("/health");
    }
}
