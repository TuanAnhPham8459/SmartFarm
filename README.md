![logo.png](SmartFarmModule/src/main/res/drawable/logo.png)

# Smart Farm

## Team member
- Chau Vi Cuong Nguyen (N01634611)
- Hoang Tran (N01613506)
- Truong An Nguyen (N01639800)
- Tuan Anh Pham (N01238459)

## Description
Smart Farm is an Android application that provides real-time environmental monitoring and automated alert systems for farming purpose.
The app displays live sensor data (temperature, humidity, light, air quality, and color detection) received from a Raspberry Pi-based hardware system.
It includes manual monitoring controls and triggers instant notifications when abnormal conditions are detected, helping farmers maintain a healthy environment remotely.

## Links
[Project GitHub](https://github.com/ChauViCuongNguyen4611/ChauViCuongNguyenLab9)
## Setup and security
- Firebase config is not in this repository. Download your own `google-services.json`
  from the Firebase console into `SmartFarmModule/` before building.
- The Raspberry Pi reads its service-account key from the path in the
  `GOOGLE_APPLICATION_CREDENTIALS` environment variable; keep that key on the Pi only.
- Firestore rules are in [`firebase/firestore.rules`](firebase/firestore.rules). See [SECURITY.md](SECURITY.md).
