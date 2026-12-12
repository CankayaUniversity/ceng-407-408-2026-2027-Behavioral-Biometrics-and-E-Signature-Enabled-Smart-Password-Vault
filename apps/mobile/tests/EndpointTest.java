package edu.cankaya.vault;

public class EndpointTest {
    public static void main(String[] args) {
        String origin = "https://vault.example:8443";
        for (String suffix : new String[]{"", "/"}) {
            assert Endpoint.health(origin + suffix).toString().equals(origin + "/health");
        }
        for (String value : new String[]{"http://host", "https://user@host", "https://",
                "https://host/path", "https://host?q", "https://host#fragment"}) {
            try {
                Endpoint.health(value);
                throw new AssertionError("Unexpected origin accepted");
            } catch (IllegalArgumentException expected) { }
        }
    }
}
