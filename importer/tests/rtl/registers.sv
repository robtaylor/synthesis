// Clocking styles that a register can keep.
module registers (
    input  logic       clk, rst_n, srst, en, en2, clr,
    input  logic [7:0] d, e,
    output logic [7:0] plain, enabled, nested, priority_, muxed, sync_reset, sync_clear, both_edges,
    output logic [7:0] async_enabled, async_value, partial, falling, enable_wins,
    output logic [3:0] count
);
    always_ff @(posedge clk) plain <= d;
    always_ff @(posedge clk) if (en) enabled <= d;
    always_ff @(posedge clk) if (en) if (en2) nested <= d;
    always_ff @(posedge clk) if (en) priority_ <= d; else if (en2) priority_ <= e;
    always_ff @(posedge clk) if (en) muxed <= en2 ? d : e;
    always_ff @(posedge clk) if (srst) sync_reset <= 8'h5a; else if (en) sync_reset <= d;
    always_ff @(posedge clk) if (clr) sync_clear <= '0; else if (en) sync_clear <= d;
    always_ff @(negedge clk) both_edges <= plain;
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) async_enabled <= '0; else if (en) async_enabled <= d;
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) async_value <= 8'ha5; else async_value <= d;
    always_ff @(posedge clk) begin
        if (en) partial[3:0] <= d[3:0];
        if (en2) partial[7:4] <= d[7:4];
    end
    always_ff @(negedge clk or negedge rst_n) if (!rst_n) falling <= '1; else falling <= falling + d;
    always_ff @(posedge clk) if (en) if (srst) enable_wins <= '0; else enable_wins <= d;
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) count <= '0; else if (en && count != 9) count <= count + 1;
endmodule
