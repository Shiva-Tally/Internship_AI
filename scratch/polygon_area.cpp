#include <cmath>
#include <cstdio>
#include <vector>
#include <iostream>
#include <algorithm>
using namespace std;

int main() {
    int n;
    if (!(cin >> n)) return 0;

    vector<pair<long long, long long>> p(n);
    double cx = 0.0, cy = 0.0;
    for (int i = 0; i < n; i++) {
        cin >> p[i].first >> p[i].second;
        cx += (double)p[i].first;
        cy += (double)p[i].second;
    }
    cx /= n;
    cy /= n;

    // Counterclockwise order = increasing polar angle around the centroid.
    // Ties (collinear with the centroid) are broken by distance so the
    // nearer point comes first and the boundary never self-crosses.
    sort(p.begin(), p.end(), [&](const pair<long long, long long>& a,
                                 const pair<long long, long long>& b) {
        double aa = atan2((double)a.second - cy, (double)a.first - cx);
        double ab = atan2((double)b.second - cy, (double)b.first - cx);
        if (aa != ab) return aa < ab;
        double da = ((double)a.first - cx) * ((double)a.first - cx) +
                    ((double)a.second - cy) * ((double)a.second - cy);
        double db = ((double)b.first - cx) * ((double)b.first - cx) +
                    ((double)b.second - cy) * ((double)b.second - cy);
        return da < db;
    });

    long long cross2 = 0;
    for (int i = 0; i < n; i++) {
        int j = (i + 1) % n;
        cross2 += p[i].first * p[j].second - p[j].first * p[i].second;
    }

    double area = llabs(cross2) / 2.0;
    printf("%.2f\n", area);
    return 0;
}
