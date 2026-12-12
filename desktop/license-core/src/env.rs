//! Environment selection (local vs prod). A prod build can never be pointed at local.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Env {
    Local,
    Prod,
}

impl Env {
    /// `build_env` is the compile-time value (`option_env!("ORARAKSHA_ENV")`), `runtime` the
    /// runtime override. Only a non-prod build honours the runtime override. Default is Prod.
    pub fn resolve(build_env: Option<&str>, runtime: Option<&str>) -> Env {
        let build = Self::parse(build_env.unwrap_or("prod")).unwrap_or(Env::Prod);
        if build == Env::Prod {
            return Env::Prod;
        }
        runtime.and_then(Self::parse).unwrap_or(build)
    }

    fn parse(s: &str) -> Option<Env> {
        match s.trim().to_lowercase().as_str() {
            "local" => Some(Env::Local),
            "prod" | "production" => Some(Env::Prod),
            _ => None,
        }
    }

    /// Base origin that serves both the license API and the RustFS S3 API.
    pub fn origin(self) -> &'static str {
        match self {
            Env::Local => "http://10.10.6.80",
            Env::Prod => "https://research.nibmg.ac.in",
        }
    }

    /// FastAPI license endpoints live under `<origin>/oraraksha/api`.
    pub fn license_api(self) -> String {
        format!("{}/oraraksha/api", self.origin())
    }

    pub fn bucket(self) -> &'static str {
        "oraraksha-bucket"
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prod_build_ignores_runtime_override() {
        assert_eq!(Env::resolve(Some("prod"), Some("local")), Env::Prod);
        assert_eq!(Env::resolve(None, Some("local")), Env::Prod);
        assert_eq!(Env::resolve(Some("garbage"), Some("local")), Env::Prod);
    }

    #[test]
    fn local_build_allows_override() {
        assert_eq!(Env::resolve(Some("local"), None), Env::Local);
        assert_eq!(Env::resolve(Some("local"), Some("prod")), Env::Prod);
    }

    #[test]
    fn urls() {
        assert_eq!(Env::Local.origin(), "http://10.10.6.80");
        assert_eq!(Env::Prod.license_api(), "https://research.nibmg.ac.in/oraraksha/api");
    }
}
